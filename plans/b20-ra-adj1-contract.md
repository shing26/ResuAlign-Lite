# B20-A — 非 revive 的 withdrawn→applied 凭空建 application（契约已冻结 v1.0）

- 仓库：`shing26/ResuAlign-Lite`
- 缺陷票：B20-A（待开 issue；源自 `plans/b20-ra-adjacent-audit.md` 项 1，issue #226 相邻缺陷）
- 勘察基线（实测）：`origin/main` = **`e4462e0f39329e220f8fe26ad4210be71cb5d623`**（= 当前 HEAD，`git fetch origin` 后确认；含 #226 修复 `673e249` / PR #235 merge；`git status --short` 在开工时仅有未跟踪的 `plans/b20-ra-adjacent-audit.md`）
- 工作区/分支：`D:\orca\workspaces\ResuAlign-Lite\b20-ra-audit`，分支 `shing26/b20-ra-audit`
- 关联：`plans/b20-ra-adjacent-audit.md`（项 1）、`plans/b19-ra-issue226.md`、`plans/224-revive-rejected-fact-source.md`、ADR-0027、ADR-0067（含 B6-RA 修订）
- 状态：**已冻结 v1.0（2026-12-16）。owner 裁决 Q1=A、Q2=A、Q3=A（全部取推荐，item 221 事件 e3563）。Q1=A store 生命周期层统一守卫（_resolve_job_update_lifecycle 扩展谓词：closed terminal + 无 application 的 applied/interview 显式转换与 applied_at-only 编辑都在持久化前抛 StatusTransitionError→422；谓词结构预留给 B20-D bulk 票复用）；Q2=A applied_at-only 422 拒绝不写库；Q3=A 覆盖 withdrawn + rejected（rejected 仅脏数据防御），delivered 保持现状。实现方按本契约开工。**

---

## 1. 背景与纵切

### 1.1 背景

`plans/b20-ra-adjacent-audit.md` 项 1 实测：对从未投递（无 `job_applications` 行）的 `draft` 岗位先 `PATCH` 成 `withdrawn`，再 `PATCH {"status":"applied"}`（**不带 `revive`**），返回 200；岗位仍为 `withdrawn`，但 `GET /api/jobs/{id}/application` 变成 200（`status=applied`），漏斗 `applications` +1，且 `upsert_job_application` 还给岗位回填了 `applied_at`。同一根因还有一个入口：`PATCH {"applied_at":"..."}`（不带 `status`）在 never-delivered `withdrawn` 岗位上也走隐式 `sync_status='applied'`，同样建 application。

与 #226 的关系：#226（`673e249`）已在 store 生命周期层 `_resolve_job_update_lifecycle` 加了 `revive=True` 的守卫，但只覆盖 `revive` 条件；`revive=False` 的 `withdrawn→applied` 走另一条 append-only 分支（`not revive and target==applied and current!=draft`）提前 return，既绕过 #226 守卫也绕过 `validate_status_transition`，随后 router 的 `applied` 分支直调 `upsert_job_application`，`existing is None` 无条件 INSERT。

本票已确认的口径（任务给定，作为契约基线）：

- **never-delivered 的 `withdrawn` 岗位 PATCH→`applied` 应 422**（与 #226 Q1=A 一致），不建 application、不改岗位、无快照/漏斗副作用。
- **有投递事实的 `withdrawn→applied` 行为不变**（对照）：存在 `job_applications` 行时，非 revive `PATCH {"status":"applied"}` 仍按当前 append-only 路径返回 200（岗位保持 `withdrawn`，既有 application 行保留/刷新），`revive=true` 仍按 #226 返回 200（`withdrawn→applied/interview` 既有允许语义）；其 application 状态漂移（B20-B）与 legacy 快照副作用（B20-C）不在本票修正。
- `bulk_update_status`（项 4 / B20-D）**本票不实现、不改行为**，只在合同里约定内部谓词可被 D 票复用。

### 1.2 纵切（当前调用链，基线 `e4462e0` 行号）

#### 路径 A：非 revive `withdrawn → applied`（never-delivered，显式 status）

```
PATCH /api/jobs/{id} {"status":"applied"}（revive 缺省 False）
  └─ api/routers/jobs.py:823-874 update_library_job
       ├─ :835 update_job(..., status="applied", revive=False)
       │    └─ job_library/__init__.py:1965-2072 update_job
       │         ├─ :2034 _collect_job_update_fields(locals())（含 status/applied_at 等全部参数）
       │         ├─ :2043-2047 _resolve_job_update_lifecycle(..., revive=False)
       │         │    ├─ :509-576 _resolve_job_update_lifecycle
       │         │    ├─ :518-520 status 非 None，读取 current (:521)
       │         │    ├─ :526-537 #226 守卫：条件含 `revive`，False 时跳过
       │         │    ├─ :538-549 append-only 分支：`not revive and target=='applied' and current!='draft'`
       │         │    │    → 对 withdrawn 直接 return (True, applied_at/今日, True)
       │         │    └─ :551-555 validate_status_transition（被 :538-549 绕过，未执行）
       │         ├─ :2050-2052 _build_job_update_assignments(..., skip_status=True)（岗位 status 不写）
       │         └─ :2058-2070 _persist_job_update(..., append_only_snapshot=True, status="applied")
       │              ├─ :2074-2174 _persist_job_update
       │              ├─ :2090-2092 should_snapshot = append_only_snapshot or status applied → True
       │              └─ :2145-2173 若 final_draft 非空 → _insert_application_snapshot（:1709-1759）
       ├─ :836-839 UserStoreError → 422（本路径未抛错）
       ├─ :846-856 target_status = canonical_status(...)，post_delivery 命中 → sync_status='applied'
       ├─ :859-863 sync_status=='applied' → upsert_job_application(user, job_id, applied_at=...)
       │    └─ job_library/__init__.py:2694-2788 upsert_job_application
       │         ├─ :2711-2712 applied = 参数或今日
       │         ├─ :2716-2722 读 job（此时 status 仍 withdrawn；applied_at 可能仍空）
       │         ├─ :2726-2730 查 existing
       │         ├─ :2731-2743 existing is None → 无条件 INSERT job_applications(status='applied')
       │         ├─ :2770-2776 若 job.applied_at 空 → 回填 library_jobs.applied_at（即使 status 仍 withdrawn）
       │         └─ :2777-2782 仅当 current ∈ ("","draft","未投递") 才把岗位 status 改成 '已投递'；withdrawn 不命中
       └─ :872 application 非 None → 返回 job 200
```

#### 路径 B：`applied_at`-only 编辑（不带 status，never-delivered withdrawn）

```
PATCH /api/jobs/{id} {"applied_at":"2026-11-01"}
  └─ api/routers/jobs.py:827-835 timeline 解析后作为 applied_at 传给 update_job(status=None)
       └─ _resolve_job_update_lifecycle:518-520 status is None → 直接 return (False, None, True)
       └─ _persist_job_update 写 job.applied_at（此时岗位仍 withdrawn）
  └─ api/routers/jobs.py:846-856 target_status=''，但 applied_at 真值 → sync_status='applied'
  └─ :859-863 upsert_job_application → :2731-2743 INSERT application
       └─ 岗位 status withdrawn 不满足 :2777-2782 晋升条件，仍为 withdrawn
```

> 清空 `{"applied_at": null}` / `{"applied_at": ""}` 时 `timeline` 把 null 映射为 `""`（`jobs.py:828-833`），`applied_at` 为 falsy → `sync_status=''`，不建 application；本票不拒绝清空操作。

#### 路径 C：有投递事实的 `withdrawn → applied`（对照，行为不变）

- 已存在 `job_applications` 行时，非 revive `PATCH {"status":"applied"}` 仍走路径 A 的 `:538-549` append-only；`upsert_job_application:2744-2769` 命中 existing 分支，只更新证据/`applied_at`/渠道/备注，不改 status（`rejected` 对齐分支 `:2746-2749` 要求 job 当前状态 ∈ applied/interview/offer，`withdrawn` 不命中）；router 返回 job 200，岗位仍 `withdrawn`。
- `revive=true` 的 delivered `withdrawn→applied/interview` 仍走 `:526-537`（app 存在不触发）→ `validate_status_transition(..., revive=True)` 放行（`status_lifecycle.py:79-80`），返回 200；已有 #226 测试锁定。

#### 路径 D：`revive=true` never-delivered withdrawn（#226 既有守卫，不动）

`_resolve_job_update_lifecycle:526-537` 在 `revive=True && current_status=='withdrawn' && target∈{applied,interview} && get_job_application() is None` 抛 `StatusTransitionError`；`update_job` 不进入 `_persist_job_update`；router `:836-839` 映射 422。既有测试 `tests/api/test_job_applications_api.py:467-521`、`tests/storage/test_job_applications.py:96-119` 锁定该行为与「无 job/application/snapshot 写入」。

---

## 2. 现状（全部 file:line / 实测，基线 `e4462e0`）

### 2.1 状态机与 `revive` 语义

- `src/resualign/job_library/status_lifecycle.py:25-36`：`draft` 可直接到 `withdrawn`（`:26`）；`withdrawn`/`rejected`/`offer` 属于 `TERMINAL_DELIVERY_STATUSES`（`:36`）；矩阵中 `withdrawn` 只允许到 `withdrawn`（`:32`）。
- `status_lifecycle.py:62-85` `validate_status_transition`：普通路径只按矩阵放行；`revive=True` 时仅「终态→非终态」额外放行（`:79-80`）。因此非 revive `withdrawn→applied` 在纯 FSM 层本应 422，是 store 的 append-only 提前 return 绕过了它（`:538-549`）。
- `status_lifecycle.py:130-194` `status_lifecycle_fields`：`target=applied` 填 `applied_at` 并清 `offer_at/rejected_at/interview_stage`（`:167-171`）；但 append-only 分支不调用它。
- `src/resualign/api/schemas.py:78-106` `JobUpdateRequest`：`revive: bool = False` 在 `:106`；请求体本身无「跳过同步」开关。
- ADR 口径：ADR-0027 单向前进 + 终态只经显式 `revive` 离开；ADR-0067 决策 1–3 规定 `job_applications` 为唯一投递事实源、`library_jobs` 状态为投影（`docs/adr/0067-job-application-spine.md:19-39`）。

### 2.2 关键实现位置与缺口

| 位置 | 现状 | 与本缺陷关系 |
| --- | --- | --- |
| `src/resualign/job_library/__init__.py:509-576` `_resolve_job_update_lifecycle` | `:518-520` status=None 直接返回；`:526-537` #226 守卫要求 `revive`；`:538-549` append-only 仅排除 `draft`，对 `withdrawn`/`rejected`/`offer` 也提前返回，跳过 `:551-555` 校验 | **主缺口**：非 revive `withdrawn→applied` 绕过 FSM；无投递事实也不拒绝；store 层提前返回导致后续 `_persist_job_update` 写快照 |
| `src/resualign/job_library/__init__.py:1965-2072` `update_job` | `:2034` 收集全部参数（含 `status`/`applied_at`，未传时为 None）；`:2043-2047` 调用生命周期解析；`:2058-2070` 持久化 | 生命周期解析在持久化前执行，可在此原子拒绝；store 直调也可覆盖 |
| `:2074-2174` `_persist_job_update` | `:2090-2092` `should_snapshot = append_only_snapshot or canonical_status(status)=='applied'`；`:2145-2173` 有定稿即写 legacy 快照 | 即使岗位不转 applied（append-only），只要请求 status=applied 也会写快照；守卫必须在调用它之前 |
| `:1709-1759` `_insert_application_snapshot` | 追加 `application_snapshots` 行（无投递事实校验） | 项 1 场景 B/store 直调会写入；拒绝路径不得触达 |
| `src/resualign/api/routers/jobs.py:823-874` `update_library_job` | `:835` update_job；`:846-856` 把显式 post-delivery status 或 applied_at-only 映射为 `sync_status`；`:857-873` `applied` 直调 `upsert_job_application`，其余调 `sync_job_application_status` | `update_job` 抛 `StatusTransitionError` 时会被 `:836-839` 映射为 422，router 不再继续同步 |
| `src/resualign/job_library/__init__.py:2694-2788` `upsert_job_application` | `:2726-2743` existing is None 无条件 INSERT `status='applied'`；`:2745-2758` 仅 rejected 对齐；`:2759-2769` 刷新证据/日期；`:2770-2776` 回填 job.applied_at；`:2777-2782` 仅空/draft/未投递才晋升岗位 | 路径 A/B 的建行发生点；`#226` 已在 store 拦截 revive 使其不触达；非 revive 未拦截 |
| `src/resualign/job_library/__init__.py:2463` `get_job_application` | 按 `(tenant_id, job_id)` 读唯一 application 行 | 复用为投递事实判定（Q3=A：行存在即事实） |
| `src/resualign/job_library/__init__.py:2560-2659` `_sync_application_for_status` | `:2604-2632` existing is None 时对 `interview/offer` 仍 INSERT；`:2607-2610` 仅挡 `target=='applied' and current=='withdrawn'` | 不在本票直接修改；bulk 旁路（项 4）经由它建行，留 D 票 |
| `src/resualign/job_library/__init__.py:3051-3228` `bulk_update_status` | `:3106-3135` 仅有 rejected 守卫；`:3136-3167` 同款过宽 append-only 分支；无 `validate_status_transition` | **本票不动**；D 票复用本票内部谓词 |
| `src/resualign/api/routers/dashboard.py:106-124,149-160` | applied 历史峰值由 `applied_at` 参与计算（`:120-121`）；`withdrawn + applied_at` 会被计入 applied | applied_at-only 若允许写入但不建 application，会继续污染看板口径（见 §10 Q2） |
| `src/resualign/api/schemas.py:325-329` `KanbanBulkStatusRequest` | 无 `revive` 字段 | bulk 接口预留说明（§2.6） |

### 2.3 复现路径（实测，隔离临时 SQLite + `TestClient`，日期 2026-12-16）

> 实测方式：临时目录 + 临时 `RESUALIGN_DATA_DIR/RESUALIGN_LOG_DIR`，每场景新建 SQLite；未触碰真实 `data/`、真实日志与密钥。下列「今天」= 运行日 `2026-12-16`。

| # | 操作序列 | 基线实测结果（`e4462e0`） |
| --- | --- | --- |
| 1a | 新建 `draft`（无 application）→ PATCH `{"status":"withdrawn","rejected_at":"2026-12-01"}` → PATCH `{"status":"applied"}`（无 revive） | 第二步 200；`GET /application` 404。第三步 **200**；job `status=withdrawn`、`applied_at=2026-12-16`、`rejected_at=2026-12-01`；application **200** `status=applied`、`applied_at=2026-12-16`；funnel `applications=1`；snapshots 0 |
| 1b | 同 1a 但先 `POST /final-draft` 保存定稿再 withdrawn→非 revive applied | 同 1a，且 snapshots **0→1**（legacy 快照被写） |
| 1c | 1a 之后 PATCH `{"applied_at":null}` | 200；job `applied_at=null`，但 application 仍 200 `status=applied`（已造出的行不会回收；仅说明现状，不在本票清理） |
| 1d | 新建 `draft` → PATCH withdrawn → PATCH `{"applied_at":"2026-11-01"}`（无 status） | **200**；job `status=withdrawn`、`applied_at=2026-11-01`；application **200** `status=applied`、`applied_at=2026-11-01`；funnel 1；snapshots 0 |
| 1e | 1d 之后 PATCH `{"applied_at":null}` | 200；job `applied_at=null`；application 仍 200 `status=applied`、`applied_at=2026-11-01` |
| 1f | 中文别名：PATCH `{"status":"放弃","rejected_at":"2026-12-01"}` → PATCH `{"status":"已投递"}` | 与 1a 相同（200，application 200 applied，funnel 1） |
| 1g | store 直调 `update_job(..., status="withdrawn")` 后（有定稿）`update_job(..., status="applied")`（revive 缺省 False） | **不抛错**；返回 job `status=withdrawn`、`applied_at=None`；snapshots **0→1**；无 application（store 不负责 app 同步，证明拒绝必须在 `_resolve_job_update_lifecycle`/持久化前） |
| 1h | store 直调 withdrawn 后 `update_job(..., applied_at="2026-11-01")`（status 缺省 None） | **不抛错**；返回 job `status=withdrawn`、`applied_at=2026-11-01`；snapshots 0；无 application（证明 store 层 applied_at-only 在前置状态下也会写字段，需守卫在持久化前） |
| 2a | 对照：已投递（`POST /application`）→ PATCH withdrawn（`rejected_at=2026-11-20`）→ PATCH `{"status":"applied"}`（无 revive） | **200**；job 仍 `withdrawn`、`rejected_at` 保留；application 仍唯一、`status=withdrawn`（`applied_at` 被刷成今天）；有定稿时 snapshots 0→1（副作用属 B20-C） |
| 2b | 对照：已投递 → PATCH withdrawn → PATCH `{"status":"applied","revive":true}` | **200**；job `applied`、`applied_at` 保留原日期、`rejected_at` 保留；application 仍 `withdrawn`、`applied_at` 变今天（漂移属 B20-B）；snapshots 0→1（B20-C） |
| 2c | 对照：`draft` 上 PATCH `{"applied_at":"2026-08-01T10:00:00Z"}`（无 status） | 200；job 被 upsert 晋升为 `已投递`/`applied`；application 200 `applied`；funnel 1（现有 `tests/api/test_timeline_followup.py:87-127` 依赖该 200 路径，本票保持） |
| 2d | 对照：已投递→withdrawn 后 PATCH `{"applied_at":"2026-11-01"}`（无 status） | 200；job `applied_at=2026-11-01`、status 仍 withdrawn；application 仍唯一 `withdrawn`、`applied_at=2026-11-01`（本票保持） |

### 2.4 既有测试与锁定行为

| 测试 | 锁定的语义 | 本票影响 |
| --- | --- | --- |
| `tests/api/test_job_applications_api.py:467-490` `test_revive_never_delivered_withdrawn_to_applied_is_rejected` | #226 revive applied → 422 + detail 含「从未投递」「不能重新打开」+ 无 application/funnel/applied_at | 必须继续通过（不得改文案/断言） |
| `tests/api/test_job_applications_api.py:493-521` `test_revive_never_delivered_withdrawn_to_interview_is_rejected` | #226 revive interview → 422 + 无 snapshot（`:518-521`） | 必须继续通过 |
| `tests/api/test_job_applications_api.py:524-546` `test_revive_delivered_withdrawn_keeps_existing_application`（applied/interview 参数化） | delivered withdrawn revive 仍 200、application 唯一、funnel 1 | 必须继续通过 |
| `tests/api/test_job_applications_api.py:137-166,192-239,241-252,350-380` | legacy PATCH applied 建行/绑定版本、draft→applied/interview/offer、draft→withdrawn 不建行、draft→rejected 422、#224 rejected revive 对齐 | 必须继续通过 |
| `tests/api/test_pipeline_board.py:296-313` `test_patch_applied_from_interview_appends_without_downgrade` | `interview → applied`（非 revive）200 且岗位保持 interview（append-only 不降级） | **append-only 不能整体删除**；只收紧终态/无事实条件时须保持通过 |
| `tests/api/test_pipeline_board.py:337-358,360-379,382-399` | offer→revive applied 保留 offer_at；非终态回退 422；delivered withdrawn→revive interview 保留 rejected_at | 必须继续通过 |
| `tests/api/test_pipeline_board.py:316-335` `test_patch_status_rejects_backward_to_draft` | offer→draft 无 revive 422 | 必须继续通过 |
| `tests/api/test_timeline_followup.py:87-127` | draft 上 `applied_at` 设置/null/空串/省略的 200 与字段清除语义 | 必须继续通过；新守卫不得把 draft 路径误拒 |
| `tests/api/test_local_ingest_snapshots.py:295-346,348-378,381-391,394-407` | 正常 applied/reapplied 写/追加快照、legacy 无快照、删除级联 | 必须继续通过；本票不改正常 applied 快照行为 |
| `tests/storage/test_job_applications.py:96-150` | store 层 #226 revive 无事实拒绝、delivered revive 允许 | 必须继续通过；新增非 revive 守卫参照同一风格 |
| `tests/storage/test_status_lifecycle.py:215-333`（尤其 `:250`、`:319-333`） | 纯 FSM：`withdrawn→applied` 非法、revive 从终态放行 | 本票不改 `status_lifecycle.py` 纯 FSM，测试应保持 |
| `tests/contracts/test_contract.py:134,178-186` | OpenAPI golden/current 快照 | 预期零 diff；不改 schema |

### 2.5 测试基线（实测）

- 本轮受影响测试文件子集（未含全量）实测命令与结果（2026-12-16，基线 `e4462e0`）：

  ```bash
  PYTHONPATH=src python -m pytest \
    tests/api/test_job_applications_api.py \
    tests/api/test_pipeline_board.py \
    tests/storage/test_job_applications.py \
    tests/storage/test_status_lifecycle.py \
    tests/api/test_timeline_followup.py -q
  # 77 passed in 271.25s（exit 0）
  ```

- 全量 pytest 基线（#226 实施记录实测，同一 `origin/main` `e4462e0` 代码）：

  ```bash
  PYTHONPATH=src python -m pytest tests/ -q
  # 1533 passed, 7 skipped（571.73s；#226 实施记录 §12.3）
  ```

  > 契约要求：本票完成后全量通过数 ≥1533 + 本票新增用例，7 skipped 不下降。开工实现阶段由实现方按 §6 重跑并记录新数字，不引用旧快照。

### 2.6 `bulk` 路径接口预留（B20-D）

- `bulk_update_status`（`src/resualign/job_library/__init__.py:3051-3228`）同样存在 `withdrawn→interview/offer` 绕过 FSM、经 `_sync_application_for_status` 建行的问题，且有同款 `:3136-3167` 过宽 append-only 分支；`KanbanBulkStatusRequest`（`schemas.py:325-329`）无 `revive` 字段。
- **本票不改 `bulk_update_status`、不改 kanban router/schema、不新增 bulk 测试断言**。本票若在 `job_library/__init__.py` 抽出内部谓词/辅助（如 `_closed_terminal_without_delivery_fact(...)` 或等价的 `(current_status, target_status, has_application)` 判定），应保持纯函数/可直接复用，供 B20-D 后续调用；不暴露公共 API、不改 OpenAPI。

### 2.7 阻塞项与降级（诚实边界）

**阻塞项（需 owner 答复后才能冻结/实现）**

1. **Q1 守卫落点与谓词结构**：推荐 store 生命周期统一守卫（§3 候选 1）；若选 router 前置（候选 2）需扩大 Allowed paths 到 `src/resualign/api/routers/jobs.py`；若选收紧 FSM/append-only 到所有终态（候选 3）会改变 delivered 现状口径，需重写 §1.1/§5。
2. **Q2 `applied_at`-only 异常组合的处置**：推荐 422 且不写库；若 owner 选择 200 更新 `applied_at` 但不建 application，需要同时处理 dashboard/看板的「withdrawn + applied_at 计入 applied」口径并重写 §5，不能在本票悄悄留投影不一致。
3. **Q3 覆盖边界（`rejected` 同构旁路 / delivered 是否保持现状）**：推荐按「closed terminal 且无投递事实」覆盖 withdrawn 与 rejected（rejected 无正常 never-delivered 路径，仅防御脏数据），delivered 非 revive 行为保持现状；若 owner 只允许最小 `withdrawn`，或要求连 delivered 非 revive applied 一并 422，需更新 §5 与受影响测试清单。

**降级/残余风险（不在本票修，如实标注）**

- **B20-B（项 2）**：delivered `withdrawn/offer` revive→applied 后 application 状态仍停在 withdrawn/offer、`applied_at` 被改写；本票保持 delivered 现状，不修。
- **B20-C（项 3）**：delivered revived / 非 revive append-only applied 仍可能写 legacy `application_snapshots`；本票只保证新增的拒绝路径在 `_persist_job_update` 前返回、不写任何快照（含已有定稿时）。
- **B20-D（项 4）**：`bulk_update_status` 仍可让 never-delivered withdrawn 批量到 interview/offer 建 application；本票只在 store 抽出可复用谓词并文档预留。
- **存量数据**：本票只阻止未来写入，不盘点/清理历史已由该路径生成的 application；无 schema/迁移改动，不自动回填或删除。
- **清空 `applied_at`**：已有 application 时清空岗位 `applied_at` 目前不会同步改/删 application（实测 1c/1e）；属投递证据刷新语义，若 owner 认为需一并处理请另开票，不在本码径内顺手改。
- **前端**：全仓 `src/resualign/static/**` 未检索到 `revive` 交互；本票后端 API 守卫不新增 UI 文案。若选 Q2=B 需明确用户提示载体，否则暂只走 API 错误 detail。

---

## 3. 修复面候选（窄）与推荐

### 候选 1（推荐）：在 store 生命周期层扩展同一投递事实守卫（`_resolve_job_update_lifecycle`）

位置：`src/resualign/job_library/__init__.py:509-576`（唯一生产文件），在 `update_job` 调用 `_persist_job_update` 之前生效。

推荐逻辑（把「终态 + 无投递事实」的判定抽成内部纯谓词/辅助函数，供 #226 与新路径共用，并为 B20-D 预留）：

1. **显式 status 路径**（保留 #226 现有 revive 文案与测试）：
   - 条件：`current_status` 为 closed terminal（至少 `withdrawn`；是否含 `rejected` 见 Q3）、`target_status ∈ {"applied","interview"}`、`store.get_job_application(tenant_id, job_id) is None`。
   - `revive=True`：保持 #226 原错误文案「从未投递的岗位不能重新打开为已投递/面试中；请使用记录投递或先重新打开为草稿」，现有测试详情断言不变。
   - `revive=False` 且 `target_status == "applied"`：在 `:538-549` append-only 分支**之前**抛 `StatusTransitionError`，文案需可读且包含「从未投递」与「记录投递」（建议：「从未投递的岗位不能直接标记为已投递；请使用记录投递或先重新打开为草稿」；非 revive `withdrawn→interview` 原由 `validate_status_transition` 抛非法转移，可保持让 validate 处理或在守卫中统一给出投递提示，二者均 422；实现选定后测试断言 detail 语义而非死锁单一措辞，除 #226 既有测试）。
   - 有 application 时（delivered）：不触发，继续原路径（append-only 200 或 revive 200），满足「有投递事实行为不变」。
2. **`applied_at`-only 路径**（无显式 status；Q2 推荐 A 的 422 语义）：
   - 当前 `:518-520` 对 `status is None` 直接返回，导致无法读取前置状态。扩展为：当 `status is None` 且 `fields.get("applied_at")` 为非空字符串（`_collect_job_update_fields` 始终包含 `applied_at` 键，未传为 None、清空为 `""`）时，读取 `current = store.get_job(...)`；若 `current_status` 为 closed terminal（withdrawn，及 Q3 决定的 rejected）且 `get_job_application(...) is None` → 抛 `StatusTransitionError`（文案含「从未投递」「记录投递」，如「从未投递的岗位不能通过编辑投递日期隐式记录投递；请使用记录投递或先重新打开为草稿」），在 `_persist_job_update` 之前，不写 job.applied_at。
   - `applied_at` 为 `None`（未传）或 `""`（显式清空）不触发；`current_status == "draft"` 不触发（保留 `tests/api/test_timeline_followup.py:87-127` 路径与 draft 上 applied_at 隐式记录投递的现有行为）；delivered withdrawn/rejected（app 存在）不触发（保持现状）；目标 job 不存在沿用 `lifecycle_found=False` → router 404。
3. 结果映射：`update_job` 抛 `StatusTransitionError`（`UserStoreError` 子类），router `jobs.py:836-839` 现有映射自动 422，`update_job` 不进入 `_persist_job_update`，router `:846-873` 不执行 → 无 job 更新、无 `application_snapshots`、无 `job_applications` INSERT、无 funnel 变化；错误体遵循 #100 JSON 契约。
4. **不动** `upsert_job_application`、router、`status_lifecycle.py` 纯 FSM、`bulk_update_status`；`_resolve_job_update_lifecycle` 只多一次 `get_job_application` 查询（与 #226 相同）。把判定抽为内部 helper（输入 current_status/target_status/has_application 或闭包）供 B20-D 复用，避免重复规则。

- 优点：单一事实判定入口；写库前原子拒绝（不产生局部状态）；覆盖 HTTP 与 store 直调；无需改 router/schema/OpenAPI；与 #226 Q2=A 先例一致；diff 最小。
- 缺点：`applied_at`-only 的前置读取从无到有；错误提示是通用 store 文案（无法依赖 HTTP 请求上下文）；若 owner 不选 Q2=A 需调整该分支。

### 候选 2：store 显式 status 守卫 + router 前置处理 `applied_at`-only

- 在 `_resolve_job_update_lifecycle` 只补显式 status 的非 revive `/revive` 统一守卫；`applied_at`-only 在 `api/routers/jobs.py:823` 开头预读 job/application（在 `update_job` 之前），发现「无 status + applied_at 非空 + 终态 + 无 application」直接 `HTTPException(422)`，避免写 job.applied_at。
- 优点：router 层可见完整请求与 API 文案；store 直调 `update_job` 不负责 applied_at 语义时更符合分层。
- 缺点：同一规则两份（store 显式 status + router applied_at-only），未来易漂移；需把 `src/resualign/api/routers/jobs.py` 纳入 Allowed paths；预读与 `update_job` 之间存在两个连接/时间窗（个人单用户风险低，但 #226 Q2 已选择 store 层收敛）；store 直调 `update_job(applied_at=...)` 仍可写 applied_at（尽管不建 application），口径半覆盖。

### 候选 3：收紧 append-only / FSM 层（非 revive 终态一律 422，含 delivered）

- 修改 `_resolve_job_update_lifecycle:538-549` 条件为 append-only 仅允许 `current ∈ {"applied","interview","offer"}`（或把 `validate_status_transition` 应用到 append-only 分支），使非 revive 的 `withdrawn/rejected → applied` 无论是否有投递事实一律 422；`applied_at`-only 仍需单独守卫（可与候选 1 的谓词合并）。
- 优点：语义最贴近 ADR-0027「终态只能经显式 revive 离开」，delivered 也不会出现 `PATCH applied` 200 但岗位不动的模糊 200。
- 缺点：改变「有投递事实的 withdrawn→applied 行为不变」的既定对照口径（当前 200 append-only 会被改为 422），需 owner 明确扩展范围、调整契约/测试/可能文档；与任务给定的对照要求冲突，不作为默认推荐。

### 推荐结论

采用**候选 1（store 生命周期统一守卫）**，按 §10 推荐口径（Q1=A、Q2=A、Q3=A）：维持 #226 的 store 层先例，最小改动同时覆盖显式 status 与 `applied_at`-only 两条 PATCH 入口，并保留 delivered 现有行为。若 owner 选择 Q2=B 或 Q3=C，需要先修订本节与 §5 AC 再冻结。

---

## 4. Allowed paths（窄；按推荐方案 v1 预列，冻结后生效）

- `src/resualign/job_library/__init__.py`（唯一生产代码文件：`_resolve_job_update_lifecycle` 守卫与内部可复用谓词；不得改 `bulk_update_status` 行为）
- `tests/api/test_job_applications_api.py`（新增 API 级回归/行为测试；不改既有 #226 等断言）
- `tests/storage/test_job_applications.py`（新增 store 级守卫测试；不改既有断言）
- `plans/b20-ra-adj1-contract.md`（本草案 → owner 答复后冻结版 + 实施记录；dispatcher 安排）

**不在 Allowed paths（预期零 diff，出现需求即停止并回报）**

- `src/resualign/api/routers/jobs.py`、`src/resualign/api/schemas.py`（候选 1 不需要改 router/schema；路由现有 422 映射生效）
- `src/resualign/job_library/status_lifecycle.py`（纯 FSM 不变）
- `src/resualign/job_library/__init__.py::bulk_update_status`（同一文件内也禁止本票改 bulk 行为；`tests/api/test_kanban_transitions.py` 零改动）
- `contracts/openapi-v1.json`、`contracts/openapi-current.json`（不改 schema/端点形状）
- `tests/fixtures/gate/*`、`src/resualign/gate.py`（ADR-0041 漂移锁无关）
- `src/resualign/static/**`、`tests/frontend/**`、`tests/extension/**`（无前端改动）
- `docs/adr/**`、其他 `docs/**`（本票不需要口径修订；若 Q3 引发 ADR 变化需 owner 另行授权）
- `tests/api/test_pipeline_board.py`、`tests/api/test_timeline_followup.py`、`tests/api/test_local_ingest_snapshots.py`（仅作为回归基线运行，本票不改其断言；若实现后发现必须改，停止回报而非擅自改）

> 若 owner 选 Q1=B（router 前置方案），需在 v2 冻结前将 `src/resualign/api/routers/jobs.py` 加入 Allowed paths 并更新 §5/§6；本轮草案不预授权。

---

## 5. Acceptance criteria（可核查；按 §10 推荐口径 A/A/A 书写，owner 改选须先更新 v2）

1. **行为级红（基线 `e4462e0`）**：新增测试在未实现守卫时失败，实现后通过。至少包括：
   - API（`tests/api/test_job_applications_api.py`）：
     - `test_patch_non_revive_withdrawn_to_applied_never_delivered_is_rejected`：新建 draft → PATCH `withdrawn`（带 `rejected_at`）→ PATCH `{"status":"applied"}`（`revive` 缺省/False）。基线为 200 + application 200；测试断言目标 422 + 无 application（基线红）。
     - `test_patch_non_revive_withdrawn_to_applied_never_delivered_leaves_no_snapshot`：先保存定稿再按上流程，断言 422 且 snapshots 不增加（基线 200 + snapshot 1）（基线红）。
     - `test_patch_applied_at_only_on_never_delivered_withdrawn_is_rejected`：新建 draft → PATCH `withdrawn` → PATCH `{"applied_at":"2026-11-01"}`（无 status）；基线为 200 + application 200 + job.applied_at 被写；测试断言目标 422 且无 application/无 applied_at 写入（基线红）。
     - 至少把中文别名（`"放弃"` / `"已投递"`）纳入参数化或独立用例，确保 `canonical_status` 别名路径同样 422（基线红）。
   - Store（`tests/storage/test_job_applications.py`）：
     - `test_non_revive_withdrawn_delivered_target_without_fact_is_rejected_at_store`（至少 `target="applied"` 参数；基线 `store.update_job(..., status="applied", revive=False)` 不抛错且写 snapshot → 红）：断言抛 `StatusTransitionError`（`UserStoreError` 子类），job `status=withdrawn`、`applied_at` 未写、`rejected_at` 保留、无 application、无 snapshot。
     - `test_applied_at_only_on_never_delivered_withdrawn_is_rejected_at_store`（基线不抛错且写 applied_at → 红）。
   - 若 Q3 选择包含 `rejected`，同类测试可参数化补 `rejected` 脏数据场景；不要求无正常路径的 `draft→rejected` 变合法。
2. **拒绝语义与无副作用（Q2/Q3 推荐 A）**：
   - 上述 never-delivered withdrawn 请求返回 **HTTP 422**，错误体为 JSON（#100 契约，含 `detail`；`detail` 可读并含「从未投递」与「记录投递」语义；#226 revive 既有测试要求含「不能重新打开」的文案保持不变）。
   - 拒绝后岗位行保持 `status` canonical 为 `withdrawn`、`applied_at` 仍为空（或编辑前值）、`rejected_at` 保持原值；`GET /api/jobs/{id}/application` 404；`GET /api/jobs/{id}/snapshots` 行数不增加（有定稿时仍为 0）；funnel `counts.applications` 不变；`job_applications` 行数不增加。
   - 拒绝必须发生在 `update_job` 调 `_persist_job_update` 之前：不得出现「返回 422 但岗位 applied_at 已写/快照已插入」的部分写。
3. **投递事实判定（与 #226 Q3=A 一致）**：守卫只以更新前 `store.get_job_application(tenant_id, job_id) is None` 作为「无投递事实」；已有 application 的岗位不触发拒绝；仅 `library_jobs.applied_at` 非空而无 application 不视为投递事实。
4. **有投递事实的对照行为不变**：
   - delivered withdrawn（存在 application）非 revive `PATCH {"status":"applied"}` 仍 **200**：岗位保持 canonical `withdrawn`，application 仍为唯一 1 行（不新增/不复制），funnel 计数不变（不要求本票修正其 status/applied_at 漂移——B20-B/审计项 2 另票）。
   - delivered withdrawn `PATCH {"applied_at":"..."}` 仍 200，岗位 `applied_at` 更新且 application 仍唯一 1 行（不新增）。
   - delivered withdrawn `revive=true` → `applied`/`interview` 仍 200（#226 既有行为/测试保持）。
   - 既有 `revive` 拒绝文案与 422 行为（#226 两用例及 store 两用例）必须原样通过，不修改既有断言。
5. **合法未投递路径不回归**：
   - `draft → applied`（非 revive）、`draft → interview/offer`、`POST /api/jobs/{id}/application`（有/无定稿 bound/unbound）、`interview → applied` 非 revive append-only（岗位保持 interview）仍按现状通过相关既有测试。
   - `draft` 上 `PATCH {"applied_at": ...}` 仍 200 且按现状不回归（`tests/api/test_timeline_followup.py:87-127` 的 null/空串/省略语义）；`applied_at` 为 null/空串时不触发新守卫。
   - `draft → withdrawn` 仍 200 且不建 application；`draft → rejected` 仍 422 且不建行（既有测试）。
6. **范围与契约**：
   - 仅修改 §4 Allowed paths；`git diff --name-only origin/main...HEAD` 之外无改动；`contracts/openapi-*.json`、`tests/fixtures/gate/`、`src/resualign/gate.py`、`src/resualign/api/routers/jobs.py`、`status_lifecycle.py` 零 diff；`bulk_update_status` 本票零行为改动、`tests/api/test_kanban_transitions.py` 零 diff。
   - 无 schema/迁移/新列；不清理/改写历史数据。
7. **门禁与证据**：§6 全部命令通过；全量 pytest 通过数 **≥1533 + 本票新增用例**、skipped = 7；coverage ≥85%；ruff、modgraph、契约测试、前端回归通过（前端预期无 diff）；证据绑定 `HEAD SHA` + `git status --short`；行为级红须有「仅回退守卫实现、保留新测试」的失败输出；由独立 Verifier 会话重跑，Implementer 不自宣通过。

---

## 6. Verification commands（仓库根；PowerShell 把 `PYTHONPATH=src` 设为 `$env:PYTHONPATH = "src"`）

```bash
# 1) 全量后端回归（#226 实施记录基线：1533 passed, 7 skipped；本票新增后应 >=1533+N passed, 7 skipped）
PYTHONPATH=src python -m pytest tests/ -q

# 2) 本票受影响文件快速回归（2026-12-16 基线子集实测 77 passed in 271.25s；含新增用例后通过数应增加）
PYTHONPATH=src python -m pytest \
  tests/api/test_job_applications_api.py \
  tests/api/test_pipeline_board.py \
  tests/api/test_timeline_followup.py \
  tests/api/test_local_ingest_snapshots.py \
  tests/storage/test_job_applications.py \
  tests/storage/test_status_lifecycle.py \
  tests/contracts/test_contract.py -q

# 3) CI Stage 2 同款覆盖率门槛（本机无 xdist 时记录并改单进程）
PYTHONPATH=src python -m pytest -n auto --cov=resualign \
  --cov-report=term-missing --cov-fail-under=85 tests/

# 4) 静态与分层棘轮（modgraph 需 UTF-8 输出）
python -m ruff check src/ tests/ benchmarks/ run.py
PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check

# 5) 前端/扩展回归（本票预期无前端 diff；CI Stage 3 同款）
npm install --prefix tests/frontend --no-audit --no-fund
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
node tests/frontend/imports-check.mjs

# 6) 范围/漂移锁检查（期望输出为空或只含 §4 Allowed paths）
git diff --name-only origin/main
git diff --name-only origin/main -- contracts tests/fixtures/gate src/resualign/gate.py \
  src/resualign/api/routers/jobs.py src/resualign/api/schemas.py \
  src/resualign/job_library/status_lifecycle.py tests/api/test_kanban_transitions.py
```

> 说明：本草案未声明全量 pytest 本轮已重跑；§2.5 的 1533/7 来自 `e4462e0` 上 #226 实施记录，77 passed 为本轮五文件子集实测。实现后证据必须现场重跑并记录新通过数。

---

## 7. Forbidden（硬约束）

- 在 owner 答复 §10 Q1–Q3 并冻结 v2 之前实现、修改源码/测试/契约、提交、push 或开 PR（本轮只读勘察）。
- 修改 §4 以外的文件；特别是 `src/resualign/api/routers/jobs.py`、`api/schemas.py`、`status_lifecycle.py`、任何 `bulk_update_status` 行为、OpenAPI 快照、gate fixture、前端、ADR/docs（除非 owner 在 v2 明确扩大授权）。
- 删除/弱化/改写任何既有断言或测试（尤其 #226 测试 `tests/api/test_job_applications_api.py:467-546`、append-only `tests/api/test_pipeline_board.py:296-313`、revive 测试 `:337-399`、timeline `tests/api/test_timeline_followup.py:87-127`、快照 `tests/api/test_local_ingest_snapshots.py:295-407`）；跳测试、关 lint/typecheck、伪造日志；Implementer 自宣通过。
- 改变有投递事实的 `withdrawn→applied` 既有对照行为（非 revive 200 append-only / revive 200）；把本票扩大成 FSM 全面收紧（候选 3）或在同 PR 顺手修 B20-B/B20-C/B20-D。
- 新增 schema/迁移/列；迁移、批量改写或删除历史 `job_applications`/`library_jobs` 数据；自动清理存量脏行。
- 把守卫放在 `_persist_job_update` 之后、在 router 写后再返回 422 造成部分写；或在拒绝路径写 `application_snapshots`/`job_applications`/改 `applied_at`。
- 以 200 no-op、404 或静默忽略代替 never-delivered withdrawn→applied 的 422；把 `applied_at=""`/`null` 的清空当投递事实拦截；把 `draft` 上 applied_at 编辑误拒破坏既有测试。
- 读取/写入真实数据或日志目录、使用真实密钥、把密钥写入证据/报告；改动其他工作区（b4/b6 等）。

---

## 8. 影响评估（既有测试 / ADR / 相邻票）

- **既有测试**：按 §2.4 全量核对，无既有测试期望 never-delivered withdrawn 非 revive applied 返回 200（`test_timeline_followup` 只从 draft 起步，`test_pipeline_board` append-only 从 interview 起步，`test_local_ingest_snapshots` 从 draft/applied 起步，#226 已把 never-delivered 用例改为 422）；预计既有测试**零修改**通过。若实现阶段出现既有测试需要修改，视为范围信号，停止并回报。
- **ADR 口径**：ADR-0027 单向前进/revive 显式；ADR-0067 单一事实源。本票是按已采纳口径补齐 PATCH 路径守卫，不需要修订 ADR；若 Q3 选择扩大/收紧口径则需 owner 决定是否另做文档修订（本票不预授权）。
- **相邻票依赖**：B20-B（事实源状态对齐）、B20-C（legacy snapshot 策略/ADR 冲突）、B20-D（bulk 守卫）均不在本票实现；B20-D 可复用本票内部谓词，但不能反推本票改 bulk。审计报告中 `upsert_job_application` 的 `applied_at` 写入/状态对齐等问题保持原样。
- **数据/性能**：仅在相关守卫路径多一次 `get_job_application` 读查询（与 #226 守卫一致），无迁移、无索引变更；单用户 SQLite 性能影响可忽略。

---

## 9. 实施顺序（owner 答复 §10 并冻结 v2 后）

1. **Owner 裁决**：答复 §10 Q1–Q3（推荐 A/A/A）；协调方更新本文件为 v2 冻结（必要改 §1/§4/§5/§6）。
2. **Implementer 隔离**：在独立 worktree/分支，从 `origin/main` 重新 `git fetch` 记录基线 SHA 与 `git status --short`；不与他人共享脏工作区。
3. **先写行为测试**：按 §5 AC1 在 `tests/api/test_job_applications_api.py`、`tests/storage/test_job_applications.py` 加新测试；在 base `e4462e0` 上运行记录红（预期：API 两显式 applied 返回 200+application/snapshot；applied_at-only 200+application+applied_at；store 不抛错/写 snapshot）；不得改既有测试。
4. **实现最小守卫**：在 `src/resualign/job_library/__init__.py` 的 `_resolve_job_update_lifecycle` 实现候选 1（内部谓词可复用）；确保所有拒绝在 `_persist_job_update` 之前，保留 #226 文案/行为与 delivered 对照；不改 router/schema/bulk/FSM。
5. **局部验证**：运行 §6 第 2 条受影响文件回归；`git diff --name-only origin/main` 仅 §4 Allowed paths；确认 OpenAPI/gate/bulk 零 diff。
6. **全量门禁 + 证据**：按 §6 跑全量 pytest、覆盖率、ruff、modgraph、前端回归；记录 HEAD SHA、`git status --short`、行为级红输出、通过数/覆盖率；把实施记录追加到本文件。
7. **独立 Verifier + 人审**：全新 `verifier` 会话（工具只读、优先不同模型）亲自重跑 §6 全部命令并核对 AC；按验收链路四问留痕；owner 书面签收后方可合并/关闭票。若实现中发现 Q2/Q3 新语义问题，回到 owner 更新 v2，不得自行扩大范围。

---

## 10. Owner 决策问题（每题 ≥2 候选 + 推荐；未答复前不得代答）

### Q1 守卫落点与谓词结构：如何覆盖非 revive 路径与 `applied_at`-only？

- **候选 A（推荐）— store 生命周期统一守卫**：在 `src/resualign/job_library/__init__.py::_resolve_job_update_lifecycle`（`:509-576`）扩展/抽出内部谓词：显式 status 的 `closed terminal + no application → applied/interview` 在 `:538-549` append-only 之前拒绝；`status is None && applied_at 非空 && closed terminal && no application` 也在持久化前拒绝。`StatusTransitionError` 经 `jobs.py:836-839` 自动 422；不改 router/schema/bulk；谓词留给 B20-D 复用。理由：单入口、原子、覆盖 store 直调、最小 diff、与 #226 Q2=A 先例一致。
- **候选 B — store 显式 status 守卫 + router 前置处理 `applied_at`-only**：`applied_at`-only 在 `api/routers/jobs.py:823` 开头预读 job/application 后直接 422，显式 status 仍在 store 守卫。理由：API 文案更可定制；代价是两份逻辑、需扩大 Allowed paths 到 `jobs.py`、预读与更新间有两个连接窗口、store 直调 applied_at-only 仍可写字段。
- **候选 C — 收紧 append-only/FSM（delivered 也一律 422）**：把 `:538-549` 限制为仅非终态（applied/interview/offer）或让 append-only 也过 `validate_status_transition`，非 revive 的 `withdrawn/rejected→applied` 对 delivered 与 never-delivered 都 422，另补 applied_at-only 守卫。理由：语义最严格贴合 ADR-0027；代价是改变任务给定的「有投递事实行为不变」对照，需扩展 §1/§5/测试清单。
- **推荐：候选 A**。若选 B/C，冻结前请明确更新 §4 Allowed paths 与 §5 对照 AC。

### Q2 `never-delivered withdrawn` 的 `applied_at`-only 编辑（无 status）如何处置？

- **候选 A（推荐）— 422 拒绝且不写库**：`PATCH {"applied_at":"..."}`（非空）落在无 application 的 withdrawn（及 Q3 若包含 rejected）岗位时，在持久化前抛 `StatusTransitionError` → 422；job 保持 `withdrawn`、`applied_at` 保持空、无 application/snapshot/funnel 变化。`applied_at: null`/`""` 清空语义与 draft/delivered 上的路径保持现状。理由：与 #226 Q1=A / ADR-0067 单一事实源一致；避免「岗位有 applied_at 但无事实源」及 dashboard `withdrawn + applied_at` 被计入 applied（`dashboard.py:106-124,149-160`）的投影污染。
- **候选 B — 200 接受 `applied_at` 编辑但不建 application**：只把 `applied_at` 写到 job，router 跳过/抑制对终态无事实岗位的隐式 `sync_status='applied'`，返回 200。理由：保留时间线字段可编辑性；代价是 `withdrawn + applied_at` 仍会被 dashboard/看板启发式算作已投递（`routers/dashboard.py:120-121`；`tests/api/test_kanban_transitions.py:390-418`），与 Q3=A「行存在即事实」冲突；若选 B 需在本票同时定义 dashboard 口径修订，范围扩大。
- **推荐：候选 A**。

### Q3 覆盖边界：仅 `withdrawn`，还是同时覆盖 `rejected` 同构旁路 / 收紧 delivered？

- **候选 A（推荐）— closed terminal 且无投递事实统一覆盖（`withdrawn` + `rejected` 脏数据防御），delivered 保持现状**：guard 对 `withdrawn` 与 `rejected` 只要 `get_job_application() is None` 即按同一谓词拒绝（`rejected` 正常无法由 never-delivered 产生——`draft→rejected` 已 422——仅防御历史/脏数据，不改变任何现有测试）；delivered 的 `withdrawn/rejected` 非 revive `applied` 与 `revive` 行为保持现状；bulk 不改，仅预留谓词给 B20-D。理由：同构闭包、规则不按状态分叉；风险最低的防御。
- **候选 B — 严格只改 `withdrawn`**：`rejected` 即使无 application 也保持旧行为（最小改动面；残留 never-delivered rejected 脏数据旁路，未来需再开票）。
- **候选 C — 同时收紧 delivered 终态**：delivered 的 `withdrawn/rejected` 非 revive `status=applied` 也按终态规则 422（或要求必须 `revive=true`），同步调整 §1.1 对照口径、受影响测试与文档说明。理由：彻底贯彻 ADR-0027；代价是扩大本票范围并推翻任务给定的「有投递事实行为不变」对照。
- **推荐：候选 A**；若 owner 选择 B 或 C，请同步修改 §5 AC4/AC5 后再冻结。

---

## 11. 修订记录

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v1 草案 | 2026-12-16 | B20-A 只读勘察 worker 初稿（基线 `e4462e0f39329e220f8fe26ad4210be71cb5d623`）：复现路径与实测（含 store 直调、applied_at-only、对照路径）、file:line 现状、候选修复面、Allowed paths、AC、验证命令、Forbidden、owner Q1–Q3。**未冻结、未实现、未提交。** |
| v1.0 冻结 | 2026-12-16 | owner 裁决 Q1–Q3 全取推荐（A/A/A，item 221 事件 e3563）；状态行改已冻结；实现方开工，先单独提交冻结契约再实现 | owner 书面答复 item 221 |

---

## 12. 实施记录（2026-12-16，B20-A 项1）

- 开工基线：`origin/main` = `e4462e0f39329e220f8fe26ad4210be71cb5d623`（`git fetch origin` 后未前进）。
- owner 裁决：item 221 事件 e3563，Q1=A、Q2=A、Q3=A（全取推荐）。
- 提交：
  - `cfb53d8` `docs(b20-a): 冻结项1修复契约 v1.0（Q1–Q3 owner 裁决全取推荐）`
  - `567706317d4046b58cf2846a95e4841b5f0da95f` `fix(jobs): 拒绝从未投递关闭终态隐式建立投递事实（B20-A 项1）`
  - 本文档记录 commit：`docs(b20-a): 记录项1实施与验证证据`（仅 `plans/b20-ra-adj1-contract.md`）
- 分支：`shing26/b20-ra-audit`；变更均在 §4 Allowed paths。

### 12.1 实现摘要

- `src/resualign/job_library/__init__.py:513-538`：抽出内部纯谓词 `_is_closed_terminal_delivery_transition(current_status, target_status)` 与 `_closed_terminal_without_delivery_fact(current_status, target_status, *, has_application)`；closed terminal 为 canonical `withdrawn`/`rejected`，目标为 canonical `applied`/`interview`，`has_application=True` 直接返回 False。不新增公共 API，供 B20-D bulk 后续复用；本票不改 `bulk_update_status`。
- `src/resualign/job_library/__init__.py::_resolve_job_update_lifecycle`（`:542-635`）：
  - 显式 status：在 `:597` append-only 分支之前，若 closed terminal + 目标 `applied`/`interview` + 更新前 `store.get_job_application(tenant_id, job_id) is None` → 抛 `StatusTransitionError`。`revive=True` 保留 #226 原文案「从未投递的岗位不能重新打开为已投递/面试中；请使用记录投递或先重新打开为草稿」；`revive=False` 抛「从未投递的岗位不能直接标记为已投递/面试中；请使用记录投递或先重新打开为草稿」。
  - `applied_at`-only（`status is None` 且 `applied_at` 非空）：读取 `current` 后按同一谓词与 application 事实判定；closed terminal 且无 application → 抛 `StatusTransitionError("从未投递的岗位不能通过编辑投递日期隐式记录投递；请使用记录投递或先重新打开为草稿")`。`applied_at` 为 `None`/`""` 走原快路径，不触发；`draft` 路径保持现状；目标 job 不存在返回 `lifecycle_found=False`（router 404）。
  - 拒绝都发生在 `update_job` 调 `_persist_job_update` 之前；router `jobs.py:836-839` 现有 `UserStoreError → 422` 映射生效；未改 router、schema、`status_lifecycle.py` 纯 FSM、`bulk_update_status`。
- 测试（未修改任何既有断言）：
  - `tests/api/test_job_applications_api.py:552-783`：新增显式 withdrawn→applied 422、无 snapshot、applied_at-only 422、中文别名（`放弃`/`已投递`/`面试中`）参数化、`applied_at` null/空串清空放行、dirty rejected 同构防御、delivered 对照 200 不变。
  - `tests/storage/test_job_applications.py:160-277`：新增 store 直调非 revive withdrawn→applied/interview 拒绝、applied_at-only 拒绝、dirty rejected 参数化防御、清空放行；断言 `StatusTransitionError`、岗位/时间戳不变、无 application/snapshot。

### 12.2 AC 对照

| AC | 结果与证据 |
| --- | --- |
| AC1 行为级红 | 仅回退守卫实现（`git checkout cfb53d8 -- src/resualign/job_library/__init__.py`）并保留新测试运行 → **15 failed, 6 passed, 31 deselected in 28.60s（exit 1）**。失败覆盖：API 显式 applied（基线 200）、无 snapshot 用例（基线 200 + snapshot）、applied_at-only（基线 200）、4 个别名参数、dirty rejected；store `[applied]`/dirty applied/revive/applied_at 为 `DID NOT RAISE StatusTransitionError`，`[interview]` 为旧 `Illegal status transition` 不含「从未投递」。6 个通过项为清空语义与 delivered 对照（预期基线即绿）。恢复守卫后收集的 21 个新用例全部通过。 |
| AC2 拒绝语义 | 新增 API 用例断言 HTTP 422、JSON 含 `detail`、`detail` 含「从未投递」「记录投递」；#226 既有 revive 用例的「不能重新打开」文案与 422 行为原样通过。 |
| AC3 事实判定 | 守卫只读更新前 `store.get_job_application(...) is None`；已有 application（delivered）不触发；仅 `library_jobs.applied_at` 非空不视为事实；`applied_at`-only 与显式 status 共用 `_closed_terminal_without_delivery_fact`。 |
| AC4 无副作用 | 拒绝在 `_persist_job_update` 之前；API/store 用例断言岗位 status 保持 `withdrawn`/`rejected`、`applied_at` 未写、`rejected_at` 保留、GET application 404、`list_job_applications` 为空、`list_application_snapshots` 为空、funnel applications 0。 |
| AC5 合法路径不回归 | 既有 #226 全部测试、`draft→applied/interview/offer/withdrawn`、`draft→rejected` 422、`interview→applied` append-only、timeline applied_at null/空串/省略、本地快照套件均通过；新增 clear 用例 2+2 个通过。 |
| AC6 交付对照 | 新增 delivered withdrawn 非 revive `status=applied` 用例 200 且岗位保持 `withdrawn`、application 唯一 1 行、funnel 1；delivered withdrawn `applied_at`-only 用例 200 且唯一 1 行；既有 delivered revive #226 用例通过。 |
| AC7 门禁与证据 | 见 12.3 全部命令 exit 0；全量 `1554 passed, 7 skipped` = 基线 1533 + 新增 21；coverage `89.39%` ≥85%。证据绑定代码 commit `567706317d4046b58cf2846a95e4841b5f0da95f` + `git status --short` 仅 `?? plans/b20-ra-adjacent-audit.md`（上一只读审计任务遗留、本票未改/未提交）。 |

### 12.3 验证命令与实测结果（实现 commit `5677063` + 本文档记录前工作树）

| 命令 | 结果 |
| --- | --- |
| `PYTHONPATH=src python -m pytest tests/ -q` | **1554 passed, 7 skipped in 446.61s (0:07:26)**（exit 0） |
| `PYTHONPATH=src python -m pytest tests/api/test_job_applications_api.py tests/api/test_pipeline_board.py tests/api/test_timeline_followup.py tests/api/test_local_ingest_snapshots.py tests/storage/test_job_applications.py tests/storage/test_status_lifecycle.py tests/contracts/test_contract.py -q` | **117 passed in 97.00s (0:01:37)**（exit 0） |
| `PYTHONPATH=src python -m pytest -n auto --cov=resualign --cov-report=term-missing --cov-fail-under=85 tests/` | **1554 passed, 7 skipped in 155.17s (0:02:35)；Total coverage: 89.39%，85% reached**（exit 0） |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | **All checks passed!**（exit 0） |
| `PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check` | **✓ 分层棘轮通过（违规 0 项，循环 0 项，api_module._ 站点 0 处）**（exit 0） |
| `npm install --prefix tests/frontend --no-audit --no-fund` + `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | **747 passed, 0 failed**（exit 0） |
| `node tests/frontend/imports-check.mjs` | **import graph OK**（exit 0） |
| `git diff --name-only origin/main` | 仅 4 个 Allowed paths：`plans/b20-ra-adj1-contract.md`、`src/resualign/job_library/__init__.py`、`tests/api/test_job_applications_api.py`、`tests/storage/test_job_applications.py` |
| `git diff --name-only origin/main -- contracts tests/fixtures/gate src/resualign/gate.py src/resualign/api/routers/jobs.py src/resualign/api/schemas.py src/resualign/job_library/status_lifecycle.py tests/api/test_kanban_transitions.py` | 空输出（敏感路径零 diff） |

### 12.4 约束与残余（如实披露）

- 本票未改 `bulk_update_status` 任何行为，也未新增 bulk 断言；`_closed_terminal_without_delivery_fact` 已按纯谓词预留，B20-D 可直接调用。
- 本票未改 router、schema、OpenAPI、`status_lifecycle.py`、gate fixture、前端/扩展、ADR/docs；无 schema/迁移/新列，无存量脏数据清理或回填。
- 既有 B20-B（delivered revive→applied 状态漂移）与 B20-C（delivered 路径 legacy snapshot）保持现状；delivered 非 revive `withdrawn→applied` 200 append-only 行为按 Q3=A 未收紧。
- 拒绝路径不写 `library_jobs` 行、不写 `application_snapshots`、不建 `job_applications`、不改 funnel；`applied_at` 为 null/空串的清除语义与 `draft` 上旧「记录投递」路径保持原样。

### 12.5 待办（按契约 §9）

- 独立 `verifier` 会话重跑 §6 全部命令并核对 AC；人审四问留痕；owner 书面签收后合并（Implementer 不自行 merge）。
