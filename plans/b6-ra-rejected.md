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

（门禁与行为级红结果回填于此）
