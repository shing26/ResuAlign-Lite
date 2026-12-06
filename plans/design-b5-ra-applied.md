# 契约 — ResuAlign「已投递」状态与投递事实源脱节（P1，冻结 v1.0；修订 v1.1）

> **修订 v1.1（协调者批准）**：`tests/storage/test_job_applications.py` 加入
> Allowed paths，但只允许把 `test_record_application_requires_final_draft`
> 这一个函数改写为对新语义的精确断言（可命名为
> `test_record_application_without_final_draft_is_unbound`）；不得删除该文件
> 其它断言或改其它测试函数。其余条款不变。

## 基线
仓库 shing26/ResuAlign-Lite，base master `6abfdc29571819f33a9bfb17de841f5ae5b55201`（第四批合并后）。

审计事实（行号可能漂移，按符号定位）：
- `src/resualign/api/routers/jobs.py` `update_library_job`：状态为 applied/已投递或带 applied_at 时调用 `upsert_job_application`，`UserStoreError` 被 `logger.info` 吞掉后照常返回成功——用户看到成功但事实源没写。
- `src/resualign/job_library/__init__.py` `upsert_job_application`：无定稿时抛「请先保存定稿，再记录投递」，因此没走过工作台的真实投递永远无法补记。
- `src/resualign/api/routers/kanban.py` 的 `/api/kanban/bulk-status` 只改岗位状态，完全不同步 `job_applications`。
- 漏斗只认 `job_applications`（`application_funnel_counts`）；`job_applications` 表允许 `version_id` NULL、`final_draft_version` 0、`draft_sha256` 空串，无需迁移。
- 应用状态枚举：applied/interview/offer/rejected/withdrawn；岗位状态为中文规范值（已投递/面试中/已拿Offer/放弃）。

## Allowed paths
- `src/resualign/job_library/__init__.py`
- `src/resualign/api/routers/jobs.py`
- `src/resualign/api/routers/kanban.py`
- `src/resualign/static/app/kanban.js`（仅在需要把同步失败显式提示时）
- `tests/api/test_job_applications_api.py`、`tests/api/test_kanban_transitions.py`、`tests/api/test_job_table_sync.py`（只扩展）
- `tests/storage/test_job_applications.py`（**契约修订 v1.1**，协调者批准：只允许改写
  `test_record_application_requires_final_draft` 一个函数为精确的新语义断言，不得动其它函数）
- `tests/frontend/**` 下新增/扩展测试
- `plans/design-b5-ra-applied.md`（契约原样 + 实施记录）

## Acceptance criteria
- **AC1 无定稿可补记**：`upsert_job_application` 不再要求定稿；无定稿时写入 `version_id=NULL`、`final_draft_version=0`、`draft_sha256=''`（如实表示未绑定证据），有定稿时行为不变（版本+sha 绑定）。不允许伪造定稿内容或版本号。
- **AC2 失败不再静默**：PATCH `/api/jobs/{id}` 进入投递后状态时，事实源写入失败必须返回错误（4xx + 可读原因），不得返回成功；成功响应只在事实源已写入后返回。
- **AC3 看板同步**：`/api/kanban/bulk-status` 把岗位置为「已投递」时创建/刷新对应 application；置为「面试中/已拿Offer」时同步 application 状态（interview/offer）；置为「放弃」只更新已存在的 application 为 withdrawn，不为从未投递的岗位凭空创建投递记录。批量幂等键重放不得重复写。
- **AC4 漏斗一致**：执行上述操作后，`application_funnel_counts`/漏斗接口的投递数与看板「已投递及以后」的岗位数一致（同一租户、同一数据集）。
- **AC5 前端可见失败**：看板拖拽/状态下拉/标记已投递的失败路径显示错误，不得显示成功（现有 toast/api 错误处理可复用；若已覆盖则仅补测试）。
- **AC6 测试**：扩展后端测试证明：无定稿记录投递成功且字段如实、PATCH 同步失败返回错误、bulk-status 进入已投递写事实源、进入放弃不凭空创建、幂等重放不重复；至少一条在 base 上行为级红。前端失败提示测试在 `tests/frontend` 下新增/扩展。
- **AC7 门禁全绿**（仓库根）：
  ```
  python -m pytest tests/ -q
  npm install --prefix tests/frontend --no-audit --no-fund
  node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
  node tests/frontend/imports-check.mjs
  for f in src/resualign/static/app/*.js; do node --input-type=module --check < "$f"; done
  ```
  后端覆盖率不得低于 CI 门槛（85%）；若本机全量过慢，如实记录并给出 CI 同一 SHA 结果，不冒充本地通过。
- **AC8 范围**：diff 只允许上述文件；不新增迁移脚本/DB schema；不改既有数据；无新依赖。

## Forbidden
- 用岗位状态冒充投递事实；写入假定稿/假版本；失败仍返回成功；为「放弃」凭空造投递；改既有断言换绿；跳测；新增依赖；合并、关闭 PR。

---

# 实施记录

## 分支与基线
- 独立 worktree：`D:\orca\workspaces\ResuAlign-Lite\b5-ra-applied`
- 分支：`shing26/b5-ra-applied`
- 起点 = `6abfdc29571819f33a9bfb17de841f5ae5b55201`（第四批 #219 合并后）

## 改动文件
1. `src/resualign/job_library/__init__.py`
   - 新增 `_application_evidence()`：统一计算 `(version_id, final_draft_version, draft_sha256)`。有定稿版本时沿用原绑定；无定稿时返回 `(None, 0, "")`；只有历史 `final_draft` 没有版本行时保持原来的 `(None, job.final_draft_version, sha)`。
   - `upsert_job_application()` 删除「无定稿抛 `UserStoreError`」分支，改调 `_application_evidence()`；无定稿时如实写 unbound 证据。
   - 新增 `_sync_application_for_status()`：把看板状态移动镜像到 `job_applications`。applied/interview/offer 缺失时创建，已存在时刷新证据并按需推进状态；withdrawn 仅更新已存在记录，绝不凭空创建。
   - `bulk_update_status()` 在两条更新分支（append-only 重记投递 / 正常状态推进）里、同一 SQLite 事务内调用 `_sync_application_for_status()`，幂等键缓存仍由路由层在写入前短路，重放不重复写。
   - 新增公开 `sync_job_application_status()`：给 legacy PATCH 入口复用同一镜像逻辑
     （applied/interview/offer 创建或刷新，withdrawn 只收敛已存在记录），返回事实源行，
     岗位不存在或从未投递即放弃时返回 `None`。
2. `src/resualign/api/routers/jobs.py`
   - `update_library_job()`：**覆盖全部投递后状态**。`已投递` 保留旧 upsert 路径（一次写入刷新证据与 applied_at）；`面试中/已拿Offer` 走 `sync_job_application_status` 创建或推进 application 并写 outcome_at；`放弃` 只更新已存在 application，从未投递不创建。显式 draft 状态不会因同时带 applied_at 而创建投递。
   - 任一事实源写入失败由 `logger.info` 吞掉改为抛 `HTTPException(422, detail)`；applied/interview/offer 的空返回值按 404 处理，withdrawn 的 no-op 视为成功；成功响应只在事实源写入后返回。
3. `tests/api/test_job_applications_api.py`（扩展）
   - 无定稿 POST 投递成功且三角色字段如实、漏斗计数 +1；旧「必须定稿」断言替换为新的 unbound 语义。
   - 旧 PATCH 记录投递在无定稿时可同步；monkeypatch 事实源写失败时 PATCH 返回 422 且带可读原因。
   - **Verifier 整改新增 4 条入口级测试**：draft→面试中 PATCH 创建 application（unbound、status=interview、applied_at/outcome_at 如实、漏斗计数 1）；applied→已拿Offer PATCH 把同一 application 推进到 offer；draft→放弃 PATCH 不创建 application（GET 404、漏斗 0）；面试中同步失败返回 422 可读原因。`applied_at + 状态` 同一 PATCH 只写一次（漏斗仍 1 行）。
4. `tests/api/test_kanban_transitions.py`（扩展）
   - bulk 已投递无定稿创建 unbound application；有定稿绑定版本 + sha；面试中/已拿Offer 更新同一记录不重复；直接进入面试中会创建；放弃只更新已存在记录、不凭空创建；幂等重放响应与事实源不变；漏斗计数与看板「已投递及以后」同口径。
5. `tests/storage/test_job_applications.py`（契约修订 v1.1 唯一允许的改动）
   - `test_record_application_requires_final_draft` → `test_record_application_without_final_draft_is_unbound`：精确断言无定稿记录成功且 `version_id is None`、`final_draft_version == 0`、`draft_sha256 == ""`、`status == "applied"`、岗位投影为「已投递」且有 `applied_at`。其它测试函数未动。
6. `tests/frontend/ra-applied-sync.test.mjs`（新增）
   - happy-dom 行为级：拖拽进入已投递失败时只出现 error toast，绝不出现「岗位状态已更新」；成功路径仍显示成功。
   - 结构级：状态下拉失败走 error toast；「标记已投递」复用 `patchStatus` 的 error toast。

## 数据语义
- 未绑定定稿的投递：`version_id = NULL`、`final_draft_version = 0`、`draft_sha256 = ''`，表示「真实投递但无定稿证据」，不借用历史版本、不编造 sha。
- 有定稿的投递：仍绑定最新 `final_draft_versions` 行的 `version_id` / `version` / `sha256`，与旧行为一致。
- 看板 → 漏斗：applied/interview/offer 视为已投递事实并落 `job_applications`；withdrawn 仅收敛已有事实源记录。漏斗计数与看板「已投递及以后」同数据集一致。
- 没有数据库迁移：`job_applications` 现有列已允许上述空值。

## 测试与证据

### base 上行为级红（旧实现）
在 base `6abfdc2` 的临时 worktree 里放入本 PR 的测试文件后运行：

```
$ PYTHONPATH=src python -m pytest tests/api/test_job_applications_api.py tests/api/test_kanban_transitions.py -q
...
FAILED tests/api/test_job_applications_api.py::test_record_without_final_draft_records_unbound_evidence
FAILED tests/api/test_job_applications_api.py::test_legacy_patch_without_final_draft_syncs_unbound_application
FAILED tests/api/test_job_applications_api.py::test_legacy_patch_returns_error_when_application_write_fails
FAILED tests/api/test_kanban_transitions.py::test_bulk_applied_creates_unbound_application_without_draft
FAILED tests/api/test_kanban_transitions.py::test_bulk_applied_binds_the_saved_final_draft
FAILED tests/api/test_kanban_transitions.py::test_bulk_interview_and_offer_update_the_same_application
FAILED tests/api/test_kanban_transitions.py::test_bulk_direct_interview_creates_the_application
FAILED tests/api/test_kanban_transitions.py::test_bulk_withdrawn_updates_existing_but_never_creates
FAILED tests/api/test_kanban_transitions.py::test_bulk_idempotency_replay_does_not_rewrite_the_application
FAILED tests/api/test_kanban_transitions.py::test_funnel_matches_board_applied_and_beyond
10 failed, 9 passed in 121.43s
```

其中 AC4 漏斗用例在 base 的原始失败行：

```
assert _funnel_applications() == len(board_applied_and_beyond)
E       AssertionError: assert 0 == 3
```

### Verifier 复核整改（AC2 PATCH 覆盖全部投递后状态）

Verifier 指出原实现只同步 PATCH applied，面试中/已拿Offer/放弃 直接 200 且事实源未写。
整改后新增入口级测试在 base `6abfdc2` 上行为级红：

```
$ PYTHONPATH=src python -m pytest -q --tb=line \
  tests/api/test_job_applications_api.py::test_patch_interview_creates_application_and_matches_funnel \
  tests/api/test_job_applications_api.py::test_patch_offer_updates_the_existing_application \
  tests/api/test_job_applications_api.py::test_patch_withdrawn_never_creates_an_application \
  tests/api/test_job_applications_api.py::test_patch_interview_sync_failure_returns_error
...
test_job_applications_api.py:202: AssertionError: {"detail":"Application not found"}   # draft→面试中未写事实源
test_job_applications_api.py:232: AssertionError: {"detail":"Application not found"}   # applied→已拿Offer 未写
test_job_applications_api.py:262: AttributeError: ... has no attribute 'sync_job_application_status'
3 failed, 1 passed in 151.07s
```

（`draft→放弃不创建` 在旧实现上本来就通过，作为防回归断言保留。）

### 修复后验证
- 本地后端（PR 测试文件）：`23 passed`（`tests/api/test_job_applications_api.py` + `tests/api/test_kanban_transitions.py`，含整改新增 4 条）。
- 本地 storage：`5 passed`。
- 本地前端全量：`713 passed`（`node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs`）。
- `node tests/frontend/imports-check.mjs` → `import graph OK`；全部 `static/app/*.js` ESM syntax check 通过。
- `ruff check src/ tests/ benchmarks/ run.py` → `All checks passed!`。
- 本机全量 `PYTHONPATH=src python -m pytest tests/ -q` → `1494 passed, 7 skipped in 439.84s`（exit 0）。
- **CI（实现 SHA `72c3296`，PR #220）全绿**：Stage 1 `1494 passed, 7 skipped`，
  总覆盖率 **89.33%**（门槛 85%），前端 `# tests 713 / # pass 713 / # fail 0`；
  Stage 2 benchmark / Stage 3 Playwright / Stage 4 cold start / Stage 5 css budget /
  Stage 6 visual snapshots 全部 `pass`。（整改前 SHA `85d6802` 也曾全绿：
  1490 passed / 89.31% / 713。）
