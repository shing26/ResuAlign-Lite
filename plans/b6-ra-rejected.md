# B6-RA — 拒信（rejected）独立于放弃（withdrawn）

- 契约：`C:\Users\Shing\AppData\Roaming\orca\chat-scratch\e7cb12d9acb8daa5334f175118ec3ee3\contract-b6-ra-rejected.md`（v1.0 + v1.1 修订）
- base：`34aa7aae259d66907e4af967371fcf3cb7b43bd3`
- 分支：`b6-ra-rejected`

## 问题

漏斗「拒信」按钮写入 `job_applications.status='rejected'`，但岗位投影把
`rejected` 与 `withdrawn` 都写成「放弃」，看板/筛选项只有五种状态，复盘也把
两者并入同一桶。用户无法区分「我放弃了」和「我被拒了」。

## 实现

### 后端

| 文件 | 改动 |
| --- | --- |
| `job_library/models.py` | `JOB_STATUSES` 加「拒信」；`JOB_STATUSES_CANONICAL` 加 `rejected`；别名「拒信」→`rejected`。 |
| `job_library/status_lifecycle.py` | `DELIVERY_TRANSITIONS` 允许 applied/interview→rejected；`rejected` 为终态；`TERMINAL_DELIVERY_STATUSES` 加 rejected；`status_lifecycle_fields` 为 rejected 写 `rejected_at` 并清跟进字段。 |
| `job_library/__init__.py` | 漏斗投影 `rejected` →「拒信」；`_sync_application_for_status` 对 rejected 只更新已存在 application；bulk-status 拒绝 draft/offer/withdrawn→rejected，并拒绝离开 rejected。 |
| `api/routers/jobs.py` | PATCH 把 rejected 纳入 `post_delivery`，同步事实源；无 application 时与 withdrawn 一样是合法 no-op。 |
| `api/routers/review.py` | 终态注释更新；`stage_distribution` 经 canonical `rejected` 独立分桶（无需额外分支）。 |
| `workspace.py` | 旧 application 别名「拒信」→rejected（不再折成 withdrawn）；`_APPLICATION_TO_JOB_STATUS` rejected→拒信。 |

不改 schema、不新增迁移、不迁移历史数据。`api/schemas.py` 的
`JobApplicationOutcomeRequest` 原本已包含 `rejected`，无需修改。

### 前端

| 文件 | 改动 |
| --- | --- |
| `static/app/format.js` | 六态词表（`JOB_STATUSES`/`JOB_STATUS_CANONICAL`/`JOB_STATUS_ALIASES`/`JOB_STATUS_LABELS`）；终态确认表新增拒信分支（拒信日期）；漏斗「结果」列渲染中文标签；终态/投递快照/引导步骤纳入 rejected。 |
| `static/app/kanban.js` | 终态判断纳入 rejected。 |
| `static/app/job-hall.js` | 终态判断、状态点色、主操作分支纳入 rejected。 |

看板列由 `JOB_STATUS_CANONICAL` 生成，新增 `rejected` 列后自动落位「拒信」，
不再进入「放弃」列。

## AC 对照

1. 漏斗 rejected → `job_applications.status='rejected'`、`library_jobs.status='拒信'`；withdrawn 仍「放弃」。
2. 五处词表/映射贯通；历史「放弃」仍归 withdrawn。
3. SQL/内存归一化：`status=拒信` 与 `status=rejected` 都命中；与 withdrawn 互不覆盖。
4. rejected 终态；applied/interview→rejected 允许；draft→rejected 422 / bulk conflict；review 行动清单不含 rejected。
5. 看板新增拒信列；review `stage_distribution` 分桶；漏斗结果列中文。
6. 漏斗/PATCH 只更新已存在 application；PATCH 同步失败 4xx。
7. 新增/精确更新测试见下。
8. 行为级红见「证据」。
9. 门禁见「证据」。

## 测试

- `tests/storage/test_status_lifecycle.py`：转移目标集合加入 rejected；补 rejected 终态、禁止 draft→rejected、rejected 生命周期字段与 revive 用例。
- `tests/api/test_job_applications_api.py`：漏斗 rejected/withdrawn 投影、PATCH rejected 同步/不凭空创建、列表筛选取值。
- `tests/api/test_kanban_transitions.py`：bulk rejected 独立落库、终态冲突、draft→rejected 阻断。
- `tests/api/test_application_funnel_api.py`：漏斗行 + review 分桶 + 岗位投影。
- `tests/api/test_dashboard.py`：rejected 不计入 declined。
- `tests/frontend/format.test.mjs`：别名/标签/rank/终态确认表 rejected 分支。
- `tests/frontend/application-funnel.test.mjs`：结果列中文标签，rejected ≠ withdrawn。
- `tests/frontend/jobs-match.test.mjs`：状态下拉五选项→六选项（v1.1 授权）。

## 证据

### 门禁（HEAD `6a8d382`，本地）

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/ -q` | **1505 passed, 7 skipped**（491.35s，EXIT=0） |
| `python -m pytest tests/ -q --cov=resualign --cov-report=term --cov-fail-under=85` | **1506 passed, 7 skipped, coverage 89.29%**（EXIT=0） |
| `npm install --prefix tests/frontend --no-audit --no-fund` | added 4 packages |
| `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | **715 passed, 0 failed** |
| `node tests/frontend/imports-check.mjs` | `import graph OK`（exit 0） |
| `node --input-type=module --check < <changed file>`（CI 同款 stdin 形式） | format.js / kanban.js / job-hall.js 均 OK |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | All checks passed |
| `PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check` | 分层棘轮通过 |
| `python scripts/make_readme_figures.py --check` | exit 0 |

### 行为级红（保留测试，只回退实现）

**前端**：只把 `format.js` 的四张状态词表回退为五态（保留其它改动），
`node --test tests/frontend/format.test.mjs tests/frontend/application-funnel.test.mjs
tests/frontend/jobs-match.test.mjs` → **138 tests / 8 failed**，均为行为断言：

```
✖ funnel result column renders Chinese labels, rejected is not withdrawn
  actual: '<td>rejected</td>'  expected: /<td>拒信<\/td>/
✖ canonicalJobStatus maps aliases and passes through unknowns
  actual: '拒信'  expected: 'rejected'
✖ jobStatusLabel maps canonical back to Chinese label
  actual: 'rejected'  expected: '拒信'
✖ jobStatusRank follows the pipeline order including rejected
  actual: -1  expected: 5
✖ jobTerminalConfirmFormHtml renders the rejected (拒信) branch
  actual: ''  expected: /name="status" value="rejected"/
✖ boardCard status dropdown follows the settings vocabulary labels
  actual: [draft, applied, interview, offer, withdrawn]
✖ boardCard status dropdown keeps all six options even for a subset vocabulary
  actual: 5  expected: 6
✖ boardCard status dropdown falls back to built-in statuses
```

恢复 `format.js` 后同三条测试 **138 passed / 0 failed**。

**后端**：只把 `job_library/__init__.py` 的
`_APPLICATION_STATUS_LABELS["rejected"]` 回退为「放弃」（保留其它改动），
`python -m pytest tests/api/test_job_applications_api.py
tests/api/test_application_funnel_api.py -q -k rejected --tb=line` →
**3 failed, 3 passed**：

```
FAILED test_funnel_rejected_marks_job_rejected_not_withdrawn
  AssertionError: assert '放弃' == '拒信'
FAILED test_job_list_filter_matches_rejected_by_label_and_canonical
  AssertionError: assert [] == ['3ad3e0ba490...5e2f11c8fd05']
FAILED test_funnel_rejected_and_withdrawn_keep_distinct_rows_and_jobs
  AssertionError: assert '放弃' == '拒信'
```

无编译/导入错误。恢复后两文件 **19 passed / 0 failed**。

### 旧口径测试的精确更新

1. `tests/storage/test_status_lifecycle.py`
   - `test_allowed_transition_targets`：applied 目标集合加 `rejected`，interview 加 `rejected`（契约修订 v1.1 授权）。
   - 新增 rejected 生命周期字段、终态、禁止 draft/offer/withdrawn→rejected、rejected 自反与 revive 用例。
2. `tests/frontend/jobs-match.test.mjs`
   - 三处「五个 canonical option」断言精确改为六个（值列表加 `rejected`，标签列表加 `拒信`，长度 5→6）。
3. `tests/frontend/format.test.mjs`
   - 用例名由「five-column pipeline order」改为「including rejected」，追加 `jobStatusRank("拒信") === 5`；既有五态 rank 断言全部保留。

### v1.2 修订（2026-12-07，协调方授权）

v1.1 遗留的岗位大厅统计被并入 draft，违反 AC5「rejected 不得并入其它档」。
v1.2 授权 `job-hall-model.js` 与 `tests/frontend/job-hall.test.mjs`：

- `jobStage`：`rejected` 返回 `"rejected"`，不再落到 `draft`。
- `computeHallStats`：初始化并累加 `stats.rejected`；`peakStage` 语义不变
  （仍按 offer_at > applied_at > 当前状态取历史峰值）。
- `job-hall.js`：指标条新增「拒信」格（值 >0 时显示），避免拒信从概览中消失。
- 测试：`job-hall.test.mjs` 新增 rejected 用例（stage/rejected 计数/draft=0/peak 不变）。

**v1.2 行为级红**：只回退 `jobStage` 的 rejected 分支与 `stats.rejected`
初始化（保留测试），`node --test tests/frontend/job-hall.test.mjs` →
**1 failed / 16 passed**：

```
✖ jobStage and computeHallStats keep rejected out of draft
  actual: 'draft'   expected: 'rejected'
jobStage= draft draft= 1 rejected= undefined
```

恢复后 **17 passed / 0 failed**，同输入 `jobStage= rejected draft= 0 rejected= 1`。

**v1.2 全量门禁复跑**：

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/ -q --cov=resualign --cov-report=term --cov-fail-under=85` | **1506 passed, 7 skipped, coverage 89.27%**（EXIT=0） |
| `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | **716 passed, 0 failed** |
| `node tests/frontend/imports-check.mjs` | `import graph OK` |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | All checks passed |
| `node --input-type=module --check < job-hall-model.js / job-hall.js` | OK |

### 已知范围外观察

无。v1.2 已把岗位大厅的 rejected 分桶补齐。

## 合并后跟进（2026-12-07，独立 Verifier 发现 AC4 漏洞）

PR #222 合并（`6a21ea9`）后，独立 Verifier 报告 AC4 未完全满足：
`PATCH /api/jobs/{id}/application` 直接调用
`update_job_application_outcome`，只校验状态枚举、不做状态转移校验，
因此已「拒信」的 application 可被改成 interview/offer 并回写
`library_jobs.status`，绕过 revive；漏斗 rejected 行也仍渲染
「面试/Offer」按钮。这是 base 上 withdrawn 既有洞的同类复制，按 AC4
「rejected 是终态」在 follow-up 修复。

- 后端 `update_job_application_outcome`：已存在 application 的 canonical
  状态为 rejected 且目标不是 rejected → `UserStoreError`（路由映射 422）。
- 前端 `funnelHtml`：rejected 行不再渲染退出按钮（保留结果列「拒信」）。
- 回归测试：
  `tests/api/test_job_applications_api.py::test_rejected_application_is_terminal_for_outcome_patch`
  与 `tests/frontend/application-funnel.test.mjs`「funnel keeps rejected
  terminal」。
- 行为级红（只回退上述两处实现，保留测试）：后端 `assert 200 == 422`；
  前端 rejected 行仍出现 `data-action="application-outcome"`。恢复后
  后端 17 passed、前端 5 passed。

修复分支 `b6-ra-rejected-followup`，基于已合并的 `origin/main`（`6a21ea9`），
不改 schema/迁移，不触碰历史数据。

**follow-up 本地门禁（`f52bb9a`）**：

| 命令 | 结果 |
| --- | --- |
| `pytest tests/ -q --cov=resualign --cov-fail-under=85` | **1507 passed, 7 skipped, 89.32%** |
| `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | **717 passed** |
| `node tests/frontend/imports-check.mjs` | import graph OK |
| `node --input-type=module --check < format.js` | OK |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | All checks passed |
| modgraph `--check` / `make_readme_figures.py --check` | 通过 / exit 0 |

CI（PR #223）Stage 1–6 全部 pass。独立 Verifier 复核另行记录。
