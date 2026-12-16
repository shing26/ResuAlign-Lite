# B20-D — bulk 批量状态转换的终态/投递事实守卫（契约已冻结 v1.0）

- 仓库：`shing26/ResuAlign-Lite`
- 缺陷票：B20-D（项 4，源自 `plans/b20-ra-adjacent-audit.md` 项 4「`POST /api/kanban/bulk-status` 缺 terminal guard / 不校验 FSM」；issue #226 相邻缺陷）
- 勘察基线（实测）：`origin/main` = **`1d1b082513d8004d1878db50d956c89c4de2e54a`**（PR #236 merge，含 B20-A `5677063` 的共享谓词）；`HEAD` 与 `origin/main` 一致；开工 `git status --short` 为空；分支 `shing26/b20-d-contract-recon`
- 工作区：`D:\orca\workspaces\ResuAlign-Lite\milkfish`
- 关联：`plans/b20-ra-adj1-contract.md`（B20-A 契约 + §12 实施记录，含 `_is_closed_terminal_delivery_transition` / `_closed_terminal_without_delivery_fact` 预留）、`plans/b20-ra-adjacent-audit.md` 项 4（仓库外只读参考，未改动）、ADR-0020 决定 8、ADR-0027、ADR-0067（含 B6-RA 修订）、ADR-0028、`tests/api/test_kanban_transitions.py` 契约说明
- 状态：**已冻结 v1.0（2026-12-16）。owner 裁决 Q1=A、Q2=A、Q3=A、Q4=A、Q5=A（全部取推荐，item 219 事件 e3590）。Q1=A store `bulk_update_status` 内逐行前置守卫 + 复用 `_closed_terminal_without_delivery_fact` 加可选目标集（bulk 传 applied/interview/offer，PATCH 默认不变）；Q2=A 逐行现有 `status:"conflict"` + `updated:false` + `error`，其余行照常，HTTP 200，不新增字段/schema；Q3=A closed terminal（withdrawn）且无 application 的目标 applied/interview/offer 拒，delivered 现状保持，rejected 既有守卫零改动；Q4=A 仅拒绝路径零快照，其余留 B20-C 裁决；Q5=A 剩余 FSM 旁路（withdrawn→draft、offer→interview/draft）不纳入本票、另开对齐票。实现方按本契约开工。**

> 实测方式：隔离临时目录（临时 `RESUALIGN_DATA_DIR` / `RESUALIGN_LOG_DIR` / `RESUALIGN_SECRET_KEY_FILE`）+ 每场景新建临时 SQLite + `TestClient` / store 直调；未读取或写入真实 `data/`、真实日志与密钥。系统日期 `2026-12-16`，下文「今天」= `2026-12-16`。所有 `file:line` 为基线 `1d1b082` 实测行号（与审计快照 `e4462e0` 行号不同，已全部重新定位）。

---

## 1. 背景与纵切

### 1.1 背景

`plans/b20-ra-adjacent-audit.md` 项 4 实测：`POST /api/kanban/bulk-status` 的 `bulk_update_status` 只手写了 `rejected` 的离开/进入守卫，**全函数不调用 `validate_status_transition`**，且存在与 B20-A 同款过宽的 append-only 分支；never-delivered 的 `withdrawn` 岗位可被批量拖到 `interview`/`offer`，经 `_sync_application_for_status` 在 `existing is None` 时无条件 INSERT `job_applications`（伪造投递事实、漏斗 +1）；`withdrawn → applied` 走 append-only 分支返回 `updated: true`，岗位状态不变但写 legacy 快照；`KanbanBulkStatusRequest` 没有 `revive` 字段，bulk 无法表达「显式重新打开」。

与 #226 / B20-A 的关系：

- #226（`673e249`）与 B20-A（`5677063`）在 **PATCH 单条路径**建立了 store 生命周期守卫，并抽出了纯谓词（基线 `src/resualign/job_library/__init__.py:509-539`）：
  - `_is_closed_terminal_delivery_transition(current_status, target_status)`
  - `_closed_terminal_without_delivery_fact(current_status, target_status, *, has_application)`
- B20-A 契约 §2.6 明确预留谓词给 B20-D 复用，且 B20-A 期间未改 `bulk_update_status`。
- 当前 `_DELIVERED_STAGE_STATUSES = {"applied", "interview"}`（`:510`）**不含 `offer`**；bulk 的 `withdrawn → offer` 是本次实测确认的独立伪造入口（§2.3 S2），复用谓词时需一并决定目标集扩展方式（Q1/Q3）。

本票待 owner 决定的核心口径（不代答，见 §10）：

- 守卫落点与谓词复用方式（Q1）
- 批量内违规行语义与响应结构（Q2）
- 覆盖边界：与 PATCH 同口径「closed terminal 且无投递事实」，还是收紧 delivered/离开终态（Q3）
- bulk 终态来源写 legacy `application_snapshots` 是随本票停止还是留 B20-C 统一裁决（Q4）
- 其余 bulk FSM 旁路（`withdrawn→draft`、`offer→interview`、`offer→draft`）是否纳入本票（Q5，额外问题）

### 1.2 纵切（当前调用链，基线 `1d1b082` 行号）

#### 路径 A：never-delivered `withdrawn → interview/offer`（伪造 application）

```
POST /api/kanban/bulk-status
  └─ api/routers/kanban.py:21-77 bulk_update_kanban_status
       ├─ :34-43 去重/空批/200 上限校验
       ├─ :44-49 context._jobs.validate_status(req.status/expected_status) → 仅词表校验
       ├─ :51-56 idempotency_key 命中直接返回缓存结果
       └─ :58-63 context._jobs.bulk_update_status(user["user_id"], job_ids, req.status, expected_status=...)
            └─ job_library/__init__.py:3110-3287 bulk_update_status
                 ├─ :3123-3130 canonical_status(_validate_status(...))
                 ├─ :3136-3151 读 row；None → not_found
                 ├─ :3152-3164 expected_status 不等 → per-row conflict
                 ├─ :3165-3179 离开 rejected → per-row conflict（B6-RA）
                 ├─ :3180-3194 进入 rejected 需 can_transition_status(row, "rejected")，否则 conflict
                 ├─ :3195-3226 target=applied 且 current!=draft → append-only 分支（见路径 B）
                 ├─ :3227-3255 普通分支 status_lifecycle_fields(dict(row), status) 直接 UPDATE library_jobs
                 │              （无 validate_status_transition；withdrawn→interview/offer 在此放行）
                 ├─ :3256-3260 重新读取 updated_row
                 ├─ :3261-3275 target=applied → _insert_application_snapshot
                 ├─ :3276-3278 _sync_application_for_status(conn, tenant_id, job_id, updated_row, status)
                 │    └─ job_library/__init__.py:2619-2718 _sync_application_for_status
                 │         ├─ :2637-2641 查 existing job_applications
                 │         ├─ :2663-2690 existing is None：仅 :2666-2669 挡 `target=='applied' and current=='withdrawn'`；
                 │         │    对 target=interview/offer 直接 INSERT job_applications（:2679-2690）
                 │         └─ :2692-2718 existing 分支刷新证据/日期/target=interview|offer 时改 status
                 └─ :3279-3286 返回 updated:true / status:"updated" / job=updated_row
       └─ :64-69 KanbanBulkStatusResponse(updated=sum(item["updated"]), total=len(job_ids), results=results)
```

#### 路径 B：never-delivered `withdrawn → applied`（假报 updated + 写快照）

```
bulk_update_status ... target=applied 且 current=withdrawn != draft
  └─ :3195-3226 append-only 分支
       ├─ :3201-3212 _insert_application_snapshot(...)（有 final_draft 时写 legacy 快照）
       ├─ :3215-3217 _sync_application_for_status(conn, tenant_id, job_id, row, status)
       │    └─ row 是更新前 withdrawn；:2666-2669 target=applied/current=withdrawn → return（不建 application）
       └─ :3218-3225 返回 updated:true / status:"updated" / job=_row_to_library_job(row)（仍是 withdrawn）
```

#### 路径 C：有投递事实（delivered）的 bulk 对照

- `withdrawn → applied`（有定稿）：仍走路径 B append-only；job 保持 `withdrawn`，application 仍唯一且 status 保持 `withdrawn`，但追加 snapshot、`updated:true`（§2.3 S5 实测）。
- `withdrawn → interview` / `withdrawn → offer`（有 application）：走普通分支，job 改为目标；`status_lifecycle_fields` 清 `rejected_at`（`:173-177`）；`_sync_application_for_status` existing 分支对 interview/offer 改 status（`:2708-2712`）（S6/S7 实测）。
- `offer → applied`（有/无定稿）：走路径 B append-only；job 保持 `offer`，application 保持 `offer`（S8 实测；有定稿时快照按 :3201-3212 追加）。
- `interview → applied` / `applied → applied`：走路径 B append-only，job 保持原状态，快照追加（§2.3 S14 实测），与 PATCH append-only「记录投递不降级」语义同源（`tests/api/test_pipeline_board.py:296-313` 锁 PATCH）。

#### 路径 D：`rejected` 既有守卫（不动）

- 离开 `rejected`（target != rejected）→ 一律 per-row conflict（`:3165-3179`），无论有无 application。
- 进入 `rejected` 需 `can_transition_status(row["status"], "rejected")`（`:3180-3194`）；`draft → rejected` conflict（既有测试锁定）。
- 实测：dirty never-delivered `rejected`（SQL 直改）bulk → applied/interview/offer 全部已 conflict、无写入（§2.3 S11）。

#### 路径 E：其他 FSM 旁路（本票范围待 Q5 裁决）

- `withdrawn → draft`：普通分支直接改 draft，清空 `rejected_at`（S9）。
- `offer → interview`：普通分支回退到 interview，清空 `offer_at`（S9b）。
- `offer → draft`：普通分支回退到 draft，application 仍停在 offer（S9c，投影漂移）。

---

## 2. 现状（全部 `file:line` / 实测，基线 `1d1b082`）

### 2.1 状态机、谓词与 `revive` 语义

- `src/resualign/job_library/status_lifecycle.py:25-34` `DELIVERY_TRANSITIONS`：`draft → {draft, applied, interview, offer, withdrawn}`（允许跳级）；`applied → {applied, interview, offer, withdrawn, rejected}`；`interview → {interview, offer, withdrawn, rejected}`；`offer → {offer, withdrawn}`；`withdrawn → {withdrawn}`；`rejected → {rejected}`。
- `status_lifecycle.py:36` `TERMINAL_DELIVERY_STATUSES = {"offer", "withdrawn", "rejected"}`。
- `status_lifecycle.py:43-47` `can_transition_status`；`:62-85` `validate_status_transition(..., revive=False)`：普通路径按矩阵放行；`revive=True` 只额外放行「终态 → 非终态」（`:79-80`）。因此单条 PATCH 中 `withdrawn/rejected → offer` 即使 `revive=True` 也 422（offer 也是终态）。
- `status_lifecycle.py:130-194` `status_lifecycle_fields`：`interview/offer` 清 `rejected_at`（`:173-177`、`:179-184`）；`withdrawn/rejected` 写 `rejected_at`（`:186-192`）；`draft` 清全部阶段时间戳（`:155-165`）。
- B20-A 共享谓词（`src/resualign/job_library/__init__.py:509-539`）：
  - `:509` `_CLOSED_TERMINAL_DELIVERY_STATUSES = {"withdrawn","rejected"}`
  - `:510` `_DELIVERED_STAGE_STATUSES = {"applied","interview"}`
  - `:513-522` `_is_closed_terminal_delivery_transition(current, target)`
  - `:525-539` `_closed_terminal_without_delivery_fact(current, target, *, has_application)`
- PATCH 调用点（`_resolve_job_update_lifecycle`，`:542-635`）：
  - `:554-574` `status is None` 且 `applied_at` 非空时，读 `current`；`closed terminal → applied` 且无 application → 抛 `StatusTransitionError`。
  - `:576-596` 显式 status：`closed terminal → applied/interview` 且无 application → 抛 `StatusTransitionError`（`revive=True` 保持 #226 文案；`False` 用 B20-A 文案）。
  - `:597-608` append-only 分支：`not revive and target == "applied" and current != "draft"` → 返回 append-only（有 application 的 delivered 终态也会进入，B20-A Q3=A 保持）。
  - `:610-614` 其余走 `validate_status_transition`。
  - `:629-631` revive 保留 `offer_at/rejected_at`。
- PATCH 路由 `src/resualign/api/routers/jobs.py:824-874`：`:836-839` `UserStoreError → 422`；`:846-856` post-delivery / applied_at-only → `sync_status`；`:859-863` applied 走 `upsert_job_application`（`:2753`）；`:865-867` 其余走 `sync_job_application_status`（`:2720`）。
- `bulk_update_status`（`:3110-3287`）没有任何 `validate_status_transition` 调用，也没有调用 `_closed_terminal_without_delivery_fact` / `_is_closed_terminal_delivery_transition`（grep 仅 `:561,565,576,580` 位于 `_resolve_job_update_lifecycle`）。

### 2.2 关键实现位置与缺口

| 位置（基线 `1d1b082`） | 现状 | 与本缺陷关系 |
| --- | --- | --- |
| `src/resualign/job_library/__init__.py:3110-3287` `bulk_update_status` | 仅 `:3165-3194` `rejected` 守卫；无 FSM 校验；无 `withdrawn`/`offer` 终态守卫；无 `revive` 形参 | **主缺口**：never-delivered withdrawn 批量 `interview/offer` 建行；`applied` append-only 假报 `updated:true` + 写快照 |
| `:3195-3226` append-only 分支 | `target=="applied" and canonical(current)!="draft"`（同 B20-A 过宽条件）；`:3201-3212` 无条件写 legacy 快照；`:3215-3217` 传更新前 `row`；`:3218-3225` 返回 `updated:true` | 终态来源 `withdrawn → applied` 出现「200 + 岗位不动 + 快照写入」；`updated:true` 名不副实 |
| `:3227-3286` 普通分支 | `status_lifecycle_fields` 后直接 UPDATE；`:3261-3275` target=applied 写快照；`:3276-3278` 传 `updated_row` 同步 application | `withdrawn → interview/offer` 在这里改状态并触发 `_sync_application_for_status` 建行；`withdrawn→draft`/`offer→interview/draft` 也在此放行 |
| `:2619-2718` `_sync_application_for_status` | existing is None 时仅 `:2666-2669` 挡 `target=="applied" and current=="withdrawn"`；`target in ("interview","offer")` 直接 INSERT（`:2679-2690`） | never-delivered withdrawn bulk→interview/offer 的建行发生点；本票不改其非 bulk 语义，由 bulk 前置守卫阻断（Q1=A） |
| `:509-539` 共享谓词 | 目标集仅 `applied/interview`（`:510`）；PATCH 调用点依赖默认行为 | 本票应复用/扩展为纯函数；需覆盖 `offer` 目标（Q1）且保证 PATCH 行为零影响 |
| `src/resualign/api/routers/kanban.py:21-77` | `:44-49` 只做词表校验；`:58-63` 直接调 store；`:64-69` 汇总 `updated` | 无前置状态检查；当前契约是 `200 + per-row results`；Q1 落点候选 |
| `src/resualign/api/schemas.py:325-329` `KanbanBulkStatusRequest` | 字段仅 `job_ids/status/expected_status/idempotency_key`；**无 `revive`** | 批量无法显式 revive；新增字段需改 schema/OpenAPI（Q2/Q3 条件） |
| `schemas.py:332-337` `KanbanBulkStatusResultItem` | 字段 `job_id/updated/status(Literal updated\|not_found\|conflict\|error)/job/error`；`error: str\|None` 已存在 | per-row 冲突可直接复用 `conflict` + `updated:false`；`error` 文案无需改 schema |
| `schemas.py:340-344` `KanbanBulkStatusResponse` | `idempotency_key/updated/total/results` | 顶层 `updated` 仅统计 `updated:true` 行 |
| `contracts/openapi-current.json:2375`、`:6117-6244` | 当前 OpenAPI 精确快照含 bulk 路径与三个 schema | `tests/contracts/test_contract.py:178-185` 要求 `app.openapi()` 与该文件逐字节一致；任何 schema 变更必须同步更新该文件 |
| `contracts/openapi-v1.json` / `contracts/incremental/manifest.json` | v1 golden **不含** kanban bulk 路径/三个 schema（grep 0）；manifest 列为新增路径/schema | 改现有 schema 字段不改集合；v1 golden 预期零 diff；若新增 path/schema 才需动 manifest |
| `src/resualign/static/app/kanban.js:77-97,146-183` | `moveBoardJob` 调 bulk；`:157` 仅在 `result.updated` 真值（数量 >0）时提示成功；`:163-168` 先按 backward/terminal 分流 | bulk 返回 `updated:0` 不会误报成功，但仍 `rerender()`；无冲突文案 |
| `src/resualign/static/app/main.js:3772-3805`（另 `:2429-2445` 批量移动） | 状态下拉 `applyStatus` 调 bulk，`.then(() => toast("岗位状态已更新","success"))` 不读 `results`；`:3786` 先判 backward；`:3789` 起 terminal 目标走 PATCH | 若 never-delivered withdrawn→非终态 被守卫判 conflict，前端仍会提示成功（HTTP 200）；本票不改前端，需在影响评估中标注后续 UX 跟进 |
| `src/resualign/static/app/job-hall.js:1784-1801` | `patchBackwardStatus` 调 bulk，`:1795-1796` 取 `result.results.find`；未检查 `updated/status`，固定 toast 成功 | 同上：冲突时前端提示失真，后续跟进 |
| `src/resualign/job_library/__init__.py:2024` `update_job` / `:2133` `_persist_job_update` / `:1768` `_insert_application_snapshot` | PATCH 路径（B20-A 已守卫）；bulk 不走这里 | 本票不得改 PATCH 语义；bulk 守卫须在自身 mutation 前生效 |
| `:2522-2536` `get_job_application`；`store_base.py:105` `RLock` | 查询 `job_applications` 唯一行；store 锁为 `threading.RLock` | 复用为「投递事实」判定；bulk 内已在 `conn` 事务中，建议直接同 `conn` 查行（见 §3） |

### 2.3 复现路径（实测，隔离临时 SQLite + `TestClient`，日期 2026-12-16）

> 所有场景均在新临时目录、每场景独立 SQLite + 独立用户下运行；未触碰真实 `data/`、真实日志与密钥。S1–S14 由同一隔离脚本实测；store 直调见 S15。数值来自本轮实测输出。

| # | 操作序列（均 `POST /api/kanban/bulk-status`，除非注明） | 基线实测结果（`1d1b082`） |
| --- | --- | --- |
| S1 | 新建 `draft`（无定稿）→ bulk `{"status":"withdrawn"}`（expected draft）→ bulk `{"status":"interview"}` | 第一步 200、`updated=1`、job withdrawn、`rejected_at=今天`、application 404；第二步 **200、`updated=1`、`results[0].status="updated"`、`job.status=interview`**；job `status=interview`、`applied_at=2026-12-16`、`rejected_at=null`；`GET /application` **200 `status=interview`**、`applied_at=2026-12-16`、`outcome_at=2026-12-16`；funnel `applications` 0→**1**；snapshots 0 |
| S2 | 同 S1 但目标 `offer` | 200、`updated=1`、`job.status=offer`、`offer_at=2026-12-16`、`applied_at=null`；application **200 `status=offer`**、`applied_at=2026-12-16`、`outcome_at=2026-12-16`；funnel 1；snapshots 0 |
| S3 | 新建 + 保存定稿 → bulk `withdrawn` → bulk `{"status":"applied"}` | 200、`updated=1`、`results[0].status="updated"`；job **仍 withdrawn**、`rejected_at=今天`、`applied_at=null`；application **404**；funnel 0；**snapshots 0→1** |
| S4 | 同 S3 但无定稿 | 200、`updated=1`；job 仍 withdrawn；application 404；snapshots 0 |
| S5 | **对照（delivered）**：保存定稿 → bulk applied（创建 app + snapshot 1）→ bulk withdrawn → bulk applied | 第三步 200、`updated=1`；job 仍 withdrawn、`applied_at=2026-12-16`、`rejected_at=今天`；application 仍唯一、**status 仍 withdrawn**、`applied_at=2026-12-16`、`outcome_at=2026-12-16`；**snapshots 1→2**；funnel 1 |
| S6 | **对照（delivered）**：bulk applied → bulk withdrawn → bulk interview | 200、`updated=1`；job `interview`、`applied_at=今天`、**`rejected_at` 被清为 null**；application `interview`、`outcome_at=今天`；funnel 1；snapshots 0 |
| S7 | **对照（delivered）**：bulk applied → bulk withdrawn → bulk offer | 200、`updated=1`；job `offer`、`offer_at=今天`、`rejected_at=null`；application `offer`、`outcome_at=今天`；funnel 1 |
| S8 | **对照（delivered）**：bulk applied → bulk interview → bulk offer → bulk applied | 末步 200、`updated=1`；job **仍 offer**、`offer_at` 保留；application **仍 offer**；snapshots 0（本场景未存定稿；有定稿时代码 :3201-3212 会追加） |
| S9 | 新建 draft → bulk withdrawn → bulk `{"status":"draft"}` | 末步 200、`updated=1`；job `draft`、`rejected_at=null`、`applied_at=null`；application 404 |
| S9b | 新建 → bulk applied → bulk interview → bulk offer → bulk `{"status":"interview"}` | 末步 200、`updated=1`；job 回退 `interview`、`offer_at=null`；application `interview` |
| S9c | 新建 → bulk applied → bulk interview → bulk offer → bulk `{"status":"draft"}` | 末步 200、`updated=1`；job `draft`、`applied_at=null`、`offer_at=null`；application **仍 offer**、`outcome_at=今天`；funnel 1（投影/事实源漂移） |
| S10 | **混合批**：A=never-delivered withdrawn；B=draft；`job_ids=[A,B,"missing-id"]` → bulk interview | 200、`total=3`、`updated=2`；A 与 B 均 `interview`、各建 application（A 为伪造）；`missing-id` 项 `{status:"not_found", updated:false, job:null}`；funnel 2 |
| S10b | **冲突形状**：新建 draft → bulk `{"status":"rejected","expected_status":"draft"}` | 200、`updated=0`、`total=1`；`results[0] = {job_id, updated:false, status:"conflict", error:null, job:{…status:draft…}}`；顶层字段 `idempotency_key/results/total/updated`；响应项字段 `error/job/job_id/status/updated`（`error` 由 Pydantic 补 null） |
| S11 | **dirty rejected**：新建 + 保存定稿 → SQL 直改 `library_jobs.status='rejected'`（无 application）→ 分别 bulk applied / interview / offer | 三次均 200、`updated=0`、`results[0].status="conflict"`、job 仍 rejected；application 404；snapshots 0；funnel 0（既有 `:3165-3179` 守卫已覆盖） |
| S12 | 中文别名：bulk `放弃`（expected draft）→ bulk `面试中`；另场景 bulk `放弃` → `已拿Offer` | 均 200、`updated=1`；job/app 分别变为 `interview` / `offer`；application 被创建（与 S1/S2 同）；证明守卫必须按 `canonical_status` 判定 |
| S13 | 合法跳级：新建 draft → bulk `{"status":"offer"}`（expected draft） | 200、`updated=1`；job `offer`、`offer_at=今天`；application 200 `offer`；funnel 1（合法前向跳级，必须保持） |
| S14 | 合法 append-only 重记：新建 + 保存定稿 → bulk applied → bulk interview → bulk applied；另 `applied → applied` | 均 200、`updated=1`；`interview→applied` 后 job 保持 interview、application 保持 interview、snapshots 1→2；`applied→applied` snapshots 1→2、job/applied 不变（PATCH「记录投递不降级」同源，建议按 Q3=A 保持） |
| S15 | **store 直调**：`JobLibraryStore.bulk_update_status("local", [withdrawn_id], "interview")`（不走 HTTP） | 返回 `[{job_id, updated:true, status:"updated", job:{status:"interview", applied_at:"2026-12-16", …}}]`；证明缺口在 store，不只在 router |

**本轮实测结论**：

- 主缺陷已按基线复现：never-delivered `withdrawn → interview/offer`（含中文别名）200 伪造 application 与漏斗；`withdrawn → applied` 假报 `updated:true` 且写快照（S1–S4、S12、S15）。
- delivered 对照行为（S5–S8）与合法前向/append-only 路径（S13–S14）均为现有测试/审计口径要求保持不变的行为，供 §5 对照 AC 使用。
- `rejected` 离开/脏数据旁路已被既有守卫覆盖（S11，基线即绿，不是本票行为级红）。
- 其他 FSM 旁路（S9/S9b/S9c）确实存在但属 Q5 范围决定项。

### 2.4 既有测试与锁定行为

| 测试（基线行号） | 锁定的语义 | 本票影响 / 约束 |
| --- | --- | --- |
| `tests/api/test_kanban_transitions.py:1-13`（模块 docstring） | bulk 响应契约：stale `expected_status` **不是** HTTP 409，而是 HTTP 200 + 逐行 `results[].status=="conflict", updated:false`，允许混合批部分成功；前端必须读 `results[]` 而非 HTTP 状态 | Q2 推荐 A 与之同构；不可改成整批 422（Q2=B）而不改此契约 |
| `:33-38` `DRAG_CHAIN`、`:126-142` `test_kanban_five_column_drag_chain` | `draft→applied→interview→offer→withdrawn` 逐步 bulk 全部 200 `updated:1` 且行投影同步 | 必须继续通过（合法前向链） |
| `:145-168` `test_kanban_expected_status_mismatch_reports_per_row_conflict` | 过期 expected 行 `conflict`、新行正常更新、`updated` 只计成功行 | 必须继续通过；新增守卫冲突沿用同形 |
| `:171-182` `test_kanban_stale_drag_transition_is_conflict_and_does_not_mutate` | 过期拖拽冲突不改状态 | 继续通过 |
| `:185-193` `test_kanban_expected_status_without_lock_moves_any_state` | 无 expected_status 时锁关闭；`applied→offer` 可更新 | 继续通过（前向合法） |
| `:196-215` `test_kanban_idempotency_key_replay_returns_cached_result` | 同 key 重放返回原结果、不二次应用；不同 payload 同 key 仍返回缓存 | 新守卫结果同样会被缓存重放；必须继续通过 |
| `:218-244` `test_job_detail_update_accepts_application_result` | PATCH `application_result` 写入/422/列表投影 | 与本票无关，继续通过（文件用例数计入基线的 15） |
| `:275-287` `test_bulk_applied_creates_unbound_application_without_draft` | **draft→applied** bulk 建无定稿绑定 application、funnel 1 | 必须继续通过（合法首次投递，非终态来源） |
| `:290-298` `test_bulk_applied_binds_the_saved_final_draft` | draft→applied 绑定当前定稿版本 sha | 继续通过 |
| `:301-310` `test_bulk_interview_and_offer_update_the_same_application` | applied→interview→offer 复用同一 application、不重复 | 继续通过 |
| `:313-321` `test_bulk_direct_interview_creates_the_application` | **draft→interview** 合法跳级可建 application | 必须继续通过（守卫不能误伤 draft 来源） |
| `:324-333` `test_bulk_withdrawn_updates_existing_but_never_creates` | 已投递→withdrawn 更新已有 application；never-delivered draft→withdrawn 不建行 | 继续通过（仅目标 withdrawn，非离开终态） |
| `:336-357` `test_bulk_rejected_is_a_distinct_terminal_status` | applied→rejected 映射拒信/application；离开 rejected→withdrawn 为 conflict 且状态不变 | 继续通过；既有 rejected 守卫零改动 |
| `:360-370` `test_bulk_rejected_from_draft_is_blocked` | draft→rejected conflict 且不建行 | 继续通过 |
| `:373-387` `test_bulk_idempotency_replay_does_not_rewrite_the_application` | 重放不重复改 application | 继续通过 |
| `:390-418` `test_funnel_matches_board_applied_and_beyond` | 看板「已投递及以后」与 funnel applications 同口径 | 继续通过；本票不得引入伪投递 |
| `tests/api/test_pipeline_board.py:177-213` `test_kanban_bulk_status_offer_writes_offer_at_and_clears_followup` | PATCH applied（带 applied_at）→ bulk offer：写 `offer_at`、保留 `applied_at`、清 next_step 等 | 继续通过（applied→offer 合法前向） |
| `tests/api/test_pipeline_board.py:216-253` `test_kanban_bulk_status_withdrawn_keeps_history_and_clears_followup` | PATCH applied → bulk withdrawn：保留 applied_at、写 rejected_at、清 followup/offer_at | 继续通过 |
| `tests/api/test_pipeline_board.py:255-293` `test_bulk_status_endpoint_validates_tenant_ownership` | 租户隔离：他人/不存在 job 为 `not_found`，`updated` 只计本人成功行 | 继续通过 |
| `tests/api/test_pipeline_board.py:296-313` `test_patch_applied_from_interview_appends_without_downgrade` | PATCH interview→applied 200 且状态保持 interview（append-only 不降级） | 必须继续通过；PATCH 行为零改动 |
| `tests/api/test_pipeline_board.py:316-334,337-358,360-379,382-407,409-433` | PATCH backward 422、revive 保留 offer_at/rejected_at、revive 只解锁终态→非终态、前向/skip 正常 | 必须继续通过；不因谓词扩展改变 PATCH 结果 |
| `tests/api/test_alignment_persistence.py:168-193` `test_bulk_update_status_single_transaction_optimistic_lock` | store 直调 `bulk_update_status` 单事务/乐观锁：updated/conflict/not_found | 继续通过；新增 store 守卫测试参照同风格 |
| `tests/api/test_alignment_persistence.py:195-223` `test_kanban_bulk_status_api_idempotent` | bulk API 幂等重放 `replay.json() == body`，`updated/total` 正确 | 响应结构必须稳定；若新增字段需同步考虑该精确比较（同 key 自比仍相等） |
| `tests/api/test_alignment_persistence.py:226-244` `test_kanban_bulk_status_limits_and_validates` | 空批/201 条/非法状态 → 422 | 继续通过；本票不新增整批 422 规则（推荐 A） |
| `tests/api/test_job_applications_api.py:467-490,493-521,525-546` | #226：never-delivered revive→applied/interview 422 + 无 snapshot；delivered revive 200 | 必须原样通过（文案「不能重新打开」等不改） |
| `tests/api/test_job_applications_api.py:552-779` | B20-A：非 revive never-delivered withdrawn→applied / applied_at-only 422、无副作用；中文别名；dirty rejected；delivered 对照 200 append-only / applied_at-only 200 | 必须原样通过；谓词扩展不得改变 PATCH 路径结果/文案口径（见 Q1） |
| `tests/storage/test_job_applications.py:97-274` | store 层 #226 拒绝/允许、B20-A withdrawn→applied/interview、applied_at-only、dirty rejected、清空放行 | 必须原样通过；新 store 级 bulk 守卫测试可追加在同文件 |
| `tests/storage/test_status_lifecycle.py:218-333`（尤其 `:241-256`、`:248`、`:304-333`） | 纯 FSM：后向非法、`withdrawn→offer` 非法、forward/revive 语义 | 本票不改 `status_lifecycle.py`，必须继续通过 |
| `tests/api/test_local_ingest_snapshots.py:295-407` | PATCH 正常投递冻结/追加快照、interview→applied 追加、legacy 无快照、删除级联 | 必须继续通过；本票不碰 PATCH snapshot 行为（Q4=A） |
| `tests/contracts/test_contract.py:134-176,178-185,187-220` | OpenAPI v1 增量模型、`openapi-current.json` 精确快照、manifest 差异 | 推荐 A 下预期零 diff；任何 schema 变更必须显式更新 `contracts/openapi-current.json` 并预列（Q2） |
| `tests/frontend/ra-applied-sync.test.mjs:86-107,111-132,135-...` | 看板 drop 失败只弹错误 toast 不冒充成功；bulk 路径断言 | 前端零改动，必须继续通过；注意 main.js/job-hall.js 冲突提示盲区（§8） |

> 既有 `test_kanban_transitions.py` 实测基线共 **15** 个用例（`pytest --collect-only -q`：`15 tests collected`），含 1 个 PATCH `application_result` 用例；本票新增用例后该文件计数应 ≥15+N，不得删除/弱化既有用例。

### 2.5 测试基线（本轮实测，基线 `1d1b082`，2026-12-16）

```bash
# 全量后端基线（本轮实跑，exit 0）
PYTHONPATH=src python -m pytest tests/ -q
# 实测：1554 passed, 7 skipped in 500.08s (0:08:20)

# 本票相关文件子集基线（本轮实跑，exit 0）
PYTHONPATH=src python -m pytest \
  tests/api/test_kanban_transitions.py \
  tests/api/test_pipeline_board.py \
  tests/api/test_alignment_persistence.py \
  tests/api/test_job_applications_api.py \
  tests/storage/test_job_applications.py \
  tests/storage/test_status_lifecycle.py \
  tests/contracts/test_contract.py -q
# 实测：131 passed in 162.63s (0:02:42)

# 收纳于测试文件的既有 bulk 用例计数
PYTHONPATH=src python -m pytest tests/api/test_kanban_transitions.py --collect-only -q
# 实测：15 tests collected
```

> 契约要求：实现完成后全量通过数 **≥1554 + 本票新增用例**、skipped = **7**；`test_kanban_transitions.py` 用例数 ≥15 + 新增。开工实现阶段须按 §6 现场重跑并记录新数字，不得引用本快照代替实现后证据。

### 2.6 bulk 响应/契约事实（供 Q2 决策）

- 请求：`KanbanBulkStatusRequest {job_ids, status, expected_status?, idempotency_key?}`（`schemas.py:325-329`），**无 `revive`**；路由 `:34-43` 去重/空批 422/200 行上限 422；`:44-49` 仅词表校验。
- 响应：`KanbanBulkStatusResponse {idempotency_key, updated, total, results[]}`；`results[]` 项为 `{job_id, updated, status, job, error}`（`schemas.py:332-344`）。store 返回 dict 未带 `error`，Pydantic 序列化补 `"error": null`（本轮 S10b 实测）。
- 冲突语义沿用现有 `status` 枚举值 `"conflict"`（`:335`；S10b/S11 实测）；`"error"` 枚举存在但当前 store 不使用。审计语「failed」在本契约推荐口径中映射为现有 `conflict` + `updated:false`，不新增枚举。
- OpenAPI：`contracts/openapi-v1.json` 不含 bulk 路径/三个 schema（grep 0）；`contracts/incremental/manifest.json` 将其列为增量新增；`contracts/openapi-current.json:2375`、`:6117-6244` 为精确快照，`tests/contracts/test_contract.py:178-185` 做全量相等断言。**若 Q2/Q3 选择新增 schema 字段/枚举/`revive`**，须在冻结前把 `src/resualign/api/schemas.py`、`contracts/openapi-current.json` 预列进 Allowed paths（若新增 schema/path 集合才需 `contracts/incremental/manifest.json`；`openapi-v1.json` 预期零 diff），并确认无其他 golden/精确匹配 fixture（本轮 grep 未发现 bulk 响应 golden 文件；现有测试均为字段断言）。
- 前端依赖：`kanban.js:157` 读顶层 `updated` 数量；`main.js:3772-3784` 与 `job-hall.js:1784-1801` 不读 `results[]` 冲突状态直接提示成功（§8）。

### 2.7 阻塞项与降级（诚实边界）

**阻塞项（需 owner 答复后才可冻结 v2/实现）**

1. **Q1 落点与谓词复用**：推荐 store `bulk_update_status` 内前置 + `_closed_terminal_without_delivery_fact` 纯函数可选 target 集扩展（PATCH 零改动）；若选 router 前置需扩大 Allowed paths 到 `routers/kanban.py` 并重写事务/覆盖论证；若选全局常量加 `offer` 需接受 PATCH 文案微变口径。
2. **Q2 批量语义/响应**：推荐逐行 `conflict` + 其余照常 + HTTP 200 + 无新字段（可选复用已有 `error` 字段）；若选整批 422 或新增字段/枚举/`revive`，§4/§5/§6 与 Allowed paths 需同步改写。
3. **Q3 覆盖边界**：推荐同 PATCH 口径「closed terminal + 无投递事实」覆盖目标 `applied/interview/offer`，delivered 现状保持；若选收紧全部终态离开或最小仅 applied/interview，需更新 §2.3 对照与 AC。
4. **Q4 snapshot 边界**：推荐只保证被拒路径不写快照、其余留 B20-C 统一裁决；若本票顺手抑制 bulk 终态来源快照，需与 C 票/ADR 口径同步并改写 §8。
5. **Q5 剩余 FSM 旁路**：推荐本票不做，另开 FSM 对齐票；若纳入需扩大 AC 与前端冲突提示影响评估。

**降级/残余风险（不在本票修，如实标注）**

- **B20-B（项 2）**：delivered `withdrawn/offer` revive→applied 后 application 状态仍停在 withdrawn/offer、`applied_at` 被刷成今天；bulk delivered 对照路径同样存在 application 状态漂移（S5/S8），本票不修。
- **B20-C（项 3）**：legacy `application_snapshots` 与 ADR-0067 决策 4/ADR-0028 的口径冲突；本票只保证新增拒绝路径不写快照（Q4=A）。
- **存量数据**：本票不盘点/清理历史已由 bulk 路径伪造的 `job_applications`/快照；无迁移、无 schema 改动。
- **前端提示**：`main.js`/`job-hall.js` 在 bulk 返回 per-row conflict 时仍可能弹成功 toast；本票 Forbidden 前端改动，需另开 UX 跟进票（与 Q2 选择无关，200 per-row 冲突契约已有此缺口）。
- **bulk revive 新能力**：当前请求无 `revive`；让批量支持重新打开需设计新字段 + 复用 #226/#224/时间戳保留语义，建议另开设计票，不在本票偷渡。

---

## 3. 修复面候选（窄）与推荐

### 候选 1（推荐）：store `bulk_update_status` 内逐行前置守卫 + 复用/扩展共享纯谓词

位置：`src/resualign/job_library/__init__.py`（唯一生产文件）；守卫位于 `bulk_update_status`（`:3110-3287`）的读行/乐观锁/rejected 守卫之后、`append-only`（`:3195`）与普通分支（`:3227`）**之前**，对该行不做任何 UPDATE/snapshot/`_sync_application_for_status`。

推荐逻辑（按 Q1=A、Q2=A、Q3=A、Q4=A 书写；实现措辞可在冻结版细化）：

1. **谓词复用（纯函数，PATCH 零行为影响）**：
   - 保持 `_DELIVERED_STAGE_STATUSES = {"applied","interview"}` 与 PATCH 默认行为不变；为 `_closed_terminal_without_delivery_fact`（或紧邻的纯辅助）增加可选目标集参数/同源纯 helper（如 `targets=_DELIVERED_STAGE_STATUSES`，bulk 传 `{"applied","interview","offer"}`）。
   - bulk 判定：`current_status = canonical_status(row["status"])`、`target_status = canonical_status(status)`；`has_application` 在同一 `conn` 事务内查 `SELECT 1 FROM job_applications WHERE tenant_id=? AND job_id=?`（不新开连接/不禁用锁；store `_lock` 为 `RLock`，见 `store_base.py:105`）。
   - `_closed_terminal_without_delivery_fact(current_status, target_status, has_application=..., targets=...)` 为 True → 记 per-row 冲突并 `continue`，**在 `:3195` append-only 与 `:3227` 普通分支之前**。
   - 不复制规则到 bulk 内；不改 `_sync_application_for_status`、`upsert_job_application`、`status_lifecycle.py`、PATCH router。
2. **逐行冲突结果（Q2=A）**：
   ```python
   results.append({
       "job_id": job_id,
       "updated": False,
       "status": "conflict",
       "job": self._row_to_library_job(row),
       # 复用现有 error 字段（schema :337 已存在，序列化已输出 null；不新增字段/枚举）
       "error": "从未投递的岗位不能批量标记为已投递/面试中/已拿Offer；请使用记录投递或先重新打开为草稿",
   })
   continue
   ```
   （文案含「从未投递」「记录投递」；是否带 `error` 文案及具体措辞由 Q2 推荐 A/实现冻结版确认；即使不填 `error` 其余结构不变。）
3. **成功行/顶层计数**：其余行照常走现有 append-only/普通分支；roùter 的 `updated=sum(1 for item in results if item["updated"])`（`kanban.py:66`）自动只计成功行；`total=len(job_ids)` 不变；混合批部分成功语义与现有 expected/rejected 冲突一致。幂等键缓存按现有路径缓存整个结果（`kanban.py:70-76`），重放一致。
4. **既有 `rejected` 守卫零改动**：`:3165-3194` 保留原顺序与语义（离开 rejected 一律 conflict；进入 rejected 需 `can_transition_status`）；新谓词对 rejected 无额外行为变化。
5. **snapshot 边界（Q4=A）**：被拒行在 append-only `:3201-3212` 之前返回，因此 never-delivered closed-terminal→applied 永不写快照；已允许的 delivered append-only 路径（如 S5）不改快照行为，留 B20-C 统一裁决（若 owner 选 Q3=B，终态来源 bulk→applied 全部 conflict，bulk 侧自然不再写终态来源快照）。

- 优点：单一 store 事实判定入口，HTTP 与 store 直调同时覆盖；同事务、原子、无部分写；复用 B20-A 谓词避免规则漂移；不改 router/schema/OpenAPI/前端；与现有 per-row conflict 契约同形；最小 diff（约 1 个生产文件）。
- 缺点：`bulk_update_status` 循环多一次同 conn 查询（200 上限内可忽略）；谓词需要一次目标集扩展设计（Q1）；前端对 per-row 冲突的成功 toast 盲区不会因本票消失（§8）。

### 候选 2：router 前置过滤/校验 + store 守卫

- 在 `api/routers/kanban.py:25-63` 调 `bulk_update_status` 前预读每个 job/application 并生成冲突结果（或整批拒绝），store 不设防或另加。
- 优点：router 可读完整请求、定制响应文案；不改 store 循环。
- 缺点：需扩大 Allowed paths 到 `routers/kanban.py`；预读与 store 事务之间非原子（并发/部分写窗口）；store 直调（测试/其他调用方）仍可伪造投递；同一规则在 router 与 PATCH store 两份，易漂移；与 B20-A Q1=A「store 生命周期统一守卫」先例不一致。

### 候选 3（较宽）：在 bulk 内引入完整 FSM 校验（对齐 `validate_status_transition`）

- 每行在 append-only 之前调用 `validate_status_transition(current, target, revive=False)`，对 append-only 重记（`applied/interview/offer → applied`）单独 carve-out；`StatusTransitionError` 映射 per-row conflict。
- 优点：一次补齐 bulk 所有非法 FSM 转移（含 S9/S9b/S9c），语义最完整。
- 缺点：改变 delivered 终态现状（如 delivered withdrawn→applied/interview/offer 变 conflict）、与「不动 delivered bulk 现状」默认冲突；需要 owner 明确扩展 Q3/Q5 范围并重写对照 AC、增加测试与前端冲突提示影响评估；不建议在本票默认承担。

### 推荐结论

采用 **候选 1**，按 §10 推荐口径（Q1=A、Q2=A、Q3=A、Q4=A、Q5=A）冻结。若 owner 选 Q1=B/C、Q2=B/C、Q3=B/C、Q4=B/C 或 Q5=B/C，须先更新本契约 §2.3/§4/§5/§6/§8 再冻结。

---

## 4. Allowed paths（窄；按推荐方案 v1 预列，冻结后生效）

- `src/resualign/job_library/__init__.py`（唯一生产代码文件：共享谓词纯扩展 + `bulk_update_status` 逐行前置守卫；不得改 PATCH 行为与既有 rejected 守卫）
- `tests/api/test_kanban_transitions.py`（新增 API 级行为/回归/对照测试；不得修改/弱化既有 15 个用例断言）
- `tests/storage/test_job_applications.py`（新增 store 级 `bulk_update_status` 守卫测试；不得修改既有断言）
- `plans/b20-ra-adj4-contract.md`（本草案 → owner 答复后冻结版 + 实施记录；dispatcher 安排）

**不在 Allowed paths（推荐方案下预期零 diff，出现需求即停止并回报）**

- `src/resualign/api/routers/kanban.py`、`src/resualign/api/routers/jobs.py`（router 不改；Q1=C 才需预列 `kanban.py`）
- `src/resualign/api/schemas.py`、`contracts/openapi-current.json`、`contracts/openapi-v1.json`、`contracts/incremental/manifest.json`、`tests/contracts/test_contract.py`（推荐 A 无 schema 变更；任何新字段/枚举/`revive` 的 Q2=C 方案必须在 v2 预列 `schemas.py` + `contracts/openapi-current.json`，并按需列 manifest/golden 与精确匹配测试）
- `src/resualign/job_library/status_lifecycle.py`（纯 FSM 不改）
- `src/resualign/gate.py`、`tests/fixtures/gate/*`（ADR-0041 漂移锁无关）
- `src/resualign/static/**`、`tests/frontend/**`、`tests/extension/**`（无前端改动；`main.js`/`job-hall.js` 冲突提示盲区另开 UX 票）
- `docs/**`（无需改 ADR/文档；若 Q3/Q4 引发 ADR 口径修订须 owner 另行授权）
- `tests/api/test_pipeline_board.py`、`tests/api/test_alignment_persistence.py`、`tests/api/test_job_applications_api.py`、`tests/api/test_local_ingest_snapshots.py`、`tests/storage/test_status_lifecycle.py`（仅作为回归基线运行，本票不改其断言；若实现后发现必须改，停止回报而非擅自改）

> 条件预列提示（未冻结前不授权）：Q1=C 需把 `src/resualign/api/routers/kanban.py` 加入 Allowed paths；Q2=C（新字段/枚举或请求 `revive`）需把 `src/resualign/api/schemas.py` 与 `contracts/openapi-current.json` 加入 Allowed paths（`contracts/openapi-v1.json` 仍预期零 diff；若新增 schema/path 集合才列 `contracts/incremental/manifest.json`）；Q5=B/C 若导致既有 PATCH/前端测试口径冲突，需先回报更新。

---

## 5. Acceptance criteria（可核查；按 §10 推荐口径 A/A/A/A/A 书写，owner 改选须先更新 v2）

1. **行为级红（基线 `1d1b082`）**：新增测试在未实现守卫时失败，实现后通过；实现阶段须记录「仅回退守卫实现、保留新测试」的失败输出。至少包括：
   - API（`tests/api/test_kanban_transitions.py`）：
     - `test_bulk_never_delivered_withdrawn_to_interview_is_conflict`：新建 draft → bulk withdrawn（expected draft）→ bulk `{"status":"interview"}`；基线为 200 + `updated=1` + job interview + application 200 + funnel 1（**红**）；目标断言 HTTP 200、顶层 `updated==0`、`results[0]["updated"] is False`、`results[0]["status"]=="conflict"`、job 仍 `withdrawn`、`applied_at` 空、`rejected_at` 保留、application 404、funnel 0、snapshots 0。
     - `test_bulk_never_delivered_withdrawn_to_offer_is_conflict`：同流程目标 `offer`；基线 200 + `updated=1` + application 200 `offer`（**红**）；目标同形 conflict + 无 application/snapshot/funnel。
     - `test_bulk_never_delivered_withdrawn_to_applied_is_conflict_and_leaves_no_snapshot`：先保存定稿再 withdrawn → bulk `applied`；基线 200 + `updated=1` + snapshots 0→1（**红**）；目标 conflict、job withdrawn、application 404、snapshots 仍为 0、funnel 0。
     - 中文别名参数化（至少 `("放弃","面试中")`、`("放弃","已投递")`、`("放弃","已拿Offer")` 或等价组合）：基线 200 + 伪造 application（**红**）；目标 conflict + 无副作用。
     - 混合批（never-withdrawn + draft，可含 `missing-id`）bulk interview：目标仅 draft 行 `updated:true` 并合法建 application，never 行 conflict 且不改写；顶层 `updated==1`、`total` 不变；基线两行都成功（**红**）。
   - Store（`tests/storage/test_job_applications.py`）：
     - `test_bulk_update_status_rejects_closed_terminal_without_fact_at_store`（参数化 target ∈ `{"applied","interview","offer"}`，有定稿）：`store.update_job(TENANT, job_id, status="withdrawn", rejected_at=...)` 后直调 `store.bulk_update_status(TENANT, [job_id], target)`；基线返回 `updated:true`/写入 application 或 snapshot（**红**）；目标断言返回单行 `updated:false`、`status=="conflict"`，job 保持 withdrawn/`applied_at` 空/`rejected_at` 保留，`get_job_application` 为 None、`list_application_snapshots` 为空。
2. **拒绝语义与无副作用（Q2/Q3 推荐 A）**：
   - bulk 请求整体 **HTTP 200**（沿用 per-row 冲突契约，不改整批 422）；违规行 `results[i]` 为 `updated:false, status:"conflict"`，`job` 为未变更行投影；若 Q2 冻结版保留 `error` 文案，则 `error` 为非空字符串且语义含「从未投递」与「记录投递」（schema 既有 `error` 字段，无新字段/枚举）。
   - 顶层 `updated` 仅统计真正写入的行；`total` 仍为去重后请求 id；混合批中合法行正常提交。
   - 违规行无部分写：`library_jobs` 的 `status/applied_at/offer_at/rejected_at/next_step/...` 全部保持请求前值；`job_applications` 行数不增；`application_snapshots` 行数不增（即使有定稿）；funnel `applications` 不变；`GET /api/jobs/{id}/application` 仍 404（never-delivered 场景）。
   - 同一批含多个违规行时逐行返回 conflict，不能只拦第一行或整批回滚合法行；同 `idempotency_key` 重放返回缓存中的原结果（不重复应用）。
3. **谓词复用与 PATCH 零影响（Q1 推荐 A/Q3 推荐 A）**：
   - bulk 守卫判定经 `_closed_terminal_without_delivery_fact`（扩展后的纯谓词；输入 canonical 状态与同事务 `has_application`），不在 `bulk_update_status` 内复制规则；谓词保持纯函数、无 IO。
   - PATCH 单条路径行为与文案保持现状：`tests/api/test_job_applications_api.py:467-779`、`tests/storage/test_job_applications.py:97-274`、`tests/api/test_pipeline_board.py:296-433` 全部原样通过；`src/resualign/api/routers/jobs.py`、`status_lifecycle.py` 零 diff。
   - 若 Q1=A 采用可选目标集参数：PATCH 调用默认集合保持 `{"applied","interview"}`，`closed terminal → offer` 的 PATCH 仍由现有 `validate_status_transition` 返回 422；`revive` 既有文案（「不能重新打开」等）与 B20-A 文案（含「从未投递」「记录投递」）不变。
4. **投递事实判定（与 B20-A Q3=A 一致）**：
   - 仅以更新前存在 `job_applications` 行（`(tenant_id, job_id)` 唯一）为投递事实；仅 `library_jobs.applied_at` 非空而无 application 不视为事实（never-delivered withdrawn 即便有 applied_at 脏值仍按无事实拒绝）。
   - `dirty rejected`（无 application）离开到任何非 rejected 目标继续由既有 `:3165-3179` 守卫 conflict、无副作用（S11；该用例基线即绿，作为回归锁定，不计入行为级红）。
   - `rejected → rejected` 现有路径继续可用，不被新谓词误伤。
5. **delivered 与合法路径不回归（Q3=A/Q4=A 对照）**：
   - 合法前向/跳级：`draft → applied / interview / offer / withdrawn`（含 bulk 从 draft 直接 interview/offer 建 application、绑定定稿、funnel 同口径）全部保持；`DRAG_CHAIN` 整链、`test_kanban_bulk_status_offer_writes_offer_at...` / `withdrawn` 等既有测试原样通过。
   - append-only 重记：`applied/interview/offer → applied`（bulk）保持 200、岗位不降级、`updated:1`、既有快照追加行为（S14）；不得因新守卫误判为 conflict；`draft→applied` 与 `draft→interview/offer` 不受影响。
   - delivered 闭终态对照保持现状（S5–S8）：有 application 的 `withdrawn → applied` 仍 200 append-only（岗位保持 withdrawn、application 保持唯一、不新增行）；`withdrawn → interview/offer`、`offer → applied` 保持原 200 行为；本票不修其 application 状态/applied_at 漂移（B20-B）与快照副作用（B20-C）。
   - 既有 `rejected` 守卫（离开 conflict、draft→rejected conflict）、租户归属 `not_found`、空批/200 上限/非法状态 422、expected_status 乐观锁与混合批部分成功语义全部保持。
6. **范围与契约**：
   - `git diff --name-only origin/main...HEAD` 仅含 §4 Allowed paths（推荐 A 实现应为 4 个文件）；`contracts/openapi-*.json`、`contracts/incremental/manifest.json`、`tests/fixtures/gate/*`、`src/resualign/gate.py`、`src/resualign/api/routers/kanban.py`、`src/resualign/api/routers/jobs.py`、`src/resualign/api/schemas.py`、`src/resualign/job_library/status_lifecycle.py`、`src/resualign/static/**` 零 diff。
   - 无 schema/迁移/新列；不清理/改写历史 `job_applications`/`application_snapshots`/`library_jobs` 数据。
   - 不修改任何既有测试断言；新增用例只增不改。
7. **门禁与证据**：
   - §6 全部命令通过；全量 pytest 通过数 **≥1554 + 本票新增用例**、skipped = 7；`tests/api/test_kanban_transitions.py` 用例数 **≥15 + 新增**；coverage ≥85%；ruff、modgraph、契约测试、前端/扩展回归、imports-check 通过（前端预期零 diff）。
   - 每条证据绑定 `HEAD SHA` + `git status --short`；行为级红须提供「仅回退守卫实现（保留新测试）」的失败输出与恢复后通过读数；由独立 `verifier` 全新会话（优先另一模型）亲自重跑 §6 命令核验，Implementer 自评/贴日志不构成通过证据。

---

## 6. Verification commands（仓库根；PowerShell 把 `PYTHONPATH=src` 设为 `$env:PYTHONPATH = "src"`）

```bash
# 1) 全量后端回归（本轮基线：1554 passed, 7 skipped in 500.08s；实现后应 >=1554+N passed, 7 skipped）
PYTHONPATH=src python -m pytest tests/ -q

# 2) 本票相关文件子集（本轮基线：131 passed in 162.63s；含新增后通过数应增加）
PYTHONPATH=src python -m pytest \
  tests/api/test_kanban_transitions.py \
  tests/api/test_pipeline_board.py \
  tests/api/test_alignment_persistence.py \
  tests/api/test_job_applications_api.py \
  tests/storage/test_job_applications.py \
  tests/storage/test_status_lifecycle.py \
  tests/contracts/test_contract.py -q

# 2b) bulk 行为主文件计数（本轮基线：15 tests collected；实现后应 >=15+N）
PYTHONPATH=src python -m pytest tests/api/test_kanban_transitions.py --collect-only -q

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

# 6) 范围/漂移锁检查（期望输出仅 §4 Allowed paths；敏感路径期望为空）
git diff --name-only origin/main
git diff --name-only origin/main -- contracts tests/fixtures/gate src/resualign/gate.py \
  src/resualign/api/routers/kanban.py src/resualign/api/routers/jobs.py \
  src/resualign/api/schemas.py src/resualign/job_library/status_lifecycle.py \
  src/resualign/static
```

> 说明：本草案 §2.5 的 1554/7、131 passed、15 collected 均为本轮在基线 `1d1b082` 上的实测读数，不替代实现后的现场重跑证据；实现后证据须绑定实现 commit 的 `HEAD SHA` 与 `git status --short`。

---

## 7. Forbidden（硬约束）

- 在 owner 答复 §10 Q1–Q5 并冻结 v2 之前实现、修改源码/测试/契约、提交、push 或开 PR（本轮只读勘察）。
- 修改 §4 以外的文件；特别是 `src/resualign/api/routers/jobs.py` 单条 PATCH 路径行为/文案、`src/resualign/job_library/status_lifecycle.py` 纯 FSM、`contracts/openapi-*.json`、`src/resualign/gate.py`/`tests/fixtures/gate/*`、`src/resualign/static/**`、`docs/**`（除非 v2 明确扩大授权并预列 Allowed paths）。
- 删除/弱化/改写任何既有断言或测试（尤其 `tests/api/test_kanban_transitions.py:126-418`、`tests/api/test_pipeline_board.py:177-433`、`tests/api/test_alignment_persistence.py:168-244`、`tests/api/test_job_applications_api.py:467-779`、`tests/storage/test_job_applications.py:97-274`、`tests/api/test_local_ingest_snapshots.py:295-407`、`tests/storage/test_status_lifecycle.py:218-333`、`tests/contracts/test_contract.py`）；跳测试、关 lint/typecheck、伪造日志/读数；Implementer 自宣通过。
- 改变 PATCH 单条路径行为（含 #226 revive 422/文案、B20-A 非 revive 422/文案、delivered 对照 200 append-only、applied_at-only 语义、纯 FSM 矩阵）。
- 在 owner 未另裁前改变 delivered bulk 现状（S5–S8：delivered withdrawn→applied/interview/offer、offer→applied、append-only 重记快照）；把本票扩大成完整 FSM 收紧（候选 3/Q5=B/C）或顺手修 B20-B/B20-C。
- 新增 schema/迁移/列（推荐 A 零 schema 变更；任何新字段/枚举/`revive` 未经 v2 预列不得改动）；迁移、批量改写或删除历史 `job_applications`/`application_snapshots`/`library_jobs` 数据；自动清理存量伪造行/快照。
- 把守卫放在 append-only/普通分支 mutation、`_insert_application_snapshot` 或 `_sync_application_for_status` 之后；在返回 conflict 后仍写 snapshot/application/改 `library_jobs`；或只在前端/路由层过滤而 store 直调仍可伪造。
- 推荐 A 下改成整批 HTTP 422/409 拒绝、或在无冲突条目时静默忽略违规行/不计入 `results`、或改动 `updated/total` 契约；弱化既有 `rejected` 守卫；跳过 `canonical_status` 导致中文别名绕过。
- 以 200 no-op 或 404/500 代替 per-row conflict；把 delivered 无投递事实判定为「有事实」（仅 `applied_at` 非空不构成事实）；把 `applied_at`-only PATCH 语义带入 bulk 守卫造成新旁路。
- 读取/写入真实数据/日志目录、使用真实密钥、把密钥写入证据或报告；改动其他工作区（`b20-ra-audit` 等）或仓库外的 `plans/b20-ra-adjacent-audit.md`。

---

## 8. 影响评估（既有测试 / ADR / 相邻票 / 前端）

- **既有测试**：按 §2.4 全量核对，无既有 bulk/ PATCH 测试期望 never-delivered closed-terminal 批量进入 delivered 阶段返回 200；无既有测试期望 `interview→applied` 的 bulk append-only 变 conflict；推荐 A 下预计既有测试**零修改**全部通过（全量 ≥1554+新增）。若实现阶段发现任何既有测试需要修改，视为范围/口径信号，停止并回报。
- **ADR 口径**：
  - ADR-0027（`docs/adr/0027-delivery-loop-job-single-source.md:19-28`）：终态只能经显式 revive 离开；bulk 无 revive，故初始终态（closed terminal + 无事实）批量进入 delivered 阶段被拒符合单向漏斗；delivered 终态/其他 FSM 旁路（Q3/Q5）本票默认保留现状，需 owner 知悉残余。
  - ADR-0067（`docs/adr/0067-job-application-spine.md:17-36`，B6-RA 修订 `:61-65`）：`job_applications` 是唯一投递事实源，`library_jobs.status` 是投影；本票阻止 bulk 伪造投递事实行，符合决策 1–3。legacy 快照与决策 4 的冲突留 B20-C（Q4）。
  - ADR-0020 决定 8（`docs/adr/0020-2.0.1-decisions.md:40-41`）：单 SQLite 事务、逐行 `updated/not_found/conflict`、乐观锁与幂等键、批次上限 200；推荐 A 保持该响应契约，不引入整批 422 或新响应字段。
  - ADR-0028（`docs/adr/0028-local-ingest-and-application-snapshot.md` 记录投递冻结/append-only 快照）：本票不触碰正常投递快照；被拒路径不写快照即符合「未投递不写快照」的守卫本意。无需修订 ADR。
- **相邻票**：
  - B20-A：谓词复用与 PATCH 零影响由 AC3 锁定；若 owner 选 Q1=B（全局常量加 offer），需同步修订 B20-A 契约中「PATCH 零影响」的表述。
  - B20-B：delivered `withdrawn/offer` revive→applied 及 bulk delivered 对照的 application 状态/applied_at 漂移保持现状，不在本票修。
  - B20-C：本票只收口被拒路径无快照；若 owner 选 Q4=B（本票抑制 bulk 终态来源快照），须与 C 票的 ADR 口径统一并在 C 的实现中覆盖 PATCH revive + bulk 两处 snapshot 调用点。
  - 后续：bulk 显式 `revive` 属新能力（schema/OpenAPI + #226/#224 守卫 + 终态时间戳保留），另开设计票；bulk 完整 FSM 对齐（S9/S9b/S9c）按 Q5 决定是否另开票。
- **前端/UX**：推荐 A 下 `kanban.js:157` 以顶层 `updated` 数量决定成功 toast，冲突批（updated=0）不误报成功但静默 `rerender()`；`main.js:3772-3784`（状态下拉）和 `job-hall.js:1784-1801`（反向批量）在 HTTP 200 + per-row conflict 时仍会弹「岗位状态已更新」。前端不在本票 Allowed paths，建议另开 UX 跟进票（读取 `results[].updated/status/error` 并展示冲突原因）；既有前端 `ra-applied-sync.test.mjs` 无需改动。
- **数据/性能**：每行在既有事务内多一次按 `(tenant_id, job_id)` 的 `job_applications` 存在性查询（该表有 `UNIQUE(tenant_id, job_id)` 约束可走索引）；批量上限 200，SQLite 单用户开销可忽略；无迁移、无索引变更、无后台任务。
- **接口契约**：推荐 A 不改请求/响应 schema、`contracts/openapi-*.json` 零 diff、无新 HTTP 状态码；仅在新增守卫冲突行携带现有可选 `error` 文案（若 Q2 冻结版保留），对既有无冲突响应无影响。

---

## 9. 实施顺序（owner 答复 §10 并冻结 v2 后）

1. **Owner 裁决**：答复 §10 Q1–Q5（推荐 A/A/A/A/A）；协调方更新本文件为 v2 冻结（必要改 §1/§3/§4/§5/§6/§8/§10）。
2. **Implementer 隔离**：在独立 worktree/分支从 `origin/main` 重新 `git fetch`，记录基线 SHA 与 `git status --short`；不与他人共享脏工作区。
3. **先写行为测试**：按 §5 AC1 在 `tests/api/test_kanban_transitions.py` 与 `tests/storage/test_job_applications.py` 追加新用例；在基线 `1d1b082` 上运行记录红（预期：API never-delivered withdrawn→interview/offer/applied 与别名返回 200+`updated=1`+application/快照；混合批全部成功；store 直调返回 updated:true/写 app 或 snapshot）；不得改既有测试。
4. **实现最小守卫**：在 `src/resualign/job_library/__init__.py` 按 Q1 推荐扩展纯谓词并给 `bulk_update_status` 加逐行前置守卫；确保拒绝在 append-only/普通分支/SNAPSHOT/`_sync_application_for_status` 之前；保留既有 rejected 守卫、PATCH 行为与 delivered 现状；不改 router/schema/FSM。
5. **局部验证**：运行 §6 第 2/2b 条子集回归；`git diff --name-only origin/main` 仅 §4 Allowed paths；确认 OpenAPI/gate/前端/PATCH 零 diff。
6. **全量门禁 + 证据**：按 §6 跑全量 pytest、覆盖率、ruff、modgraph、前端/扩展回归；记录 HEAD SHA、`git status --short`、行为级红输出（回退守卫仅留测试）、通过数（≥1554+N）/skipped 7/coverage；把实施记录追加到本文件。
7. **独立 Verifier + 人审**：全新 `verifier` 会话（只读工具、优先不同模型）亲自重跑 §6 全部命令并核对 AC；按验收链路四问留痕；owner 书面签收后方可合并/关闭票。若实现中发现 Q2/Q3/Q4 新语义问题，回到 owner 更新 v2，不得自行扩大范围。

---

## 10. Owner 决策问题（每题 ≥2 候选 + 推荐；未答复前不得代答）

### Q1 守卫落点与谓词复用：store 内还是 router 前置？`offer` 目标如何纳入？

- **候选 A（推荐）— store `bulk_update_status` 内逐行前置 + 共享纯谓词可选目标集扩展**：在 `src/resualign/job_library/__init__.py:3110-3287` 的读行/expected_status/rejected 守卫之后、`:3195` append-only 与 `:3227` 普通分支之前判定；复用 `_closed_terminal_without_delivery_fact` 并为其增加可选 target 集（默认保持 PATCH 现有 `{"applied","interview"}`，bulk 传 `{"applied","interview","offer"}`）；同事务 `conn` 查 `job_applications` 是否存在；不改 router/schema/PATCH 调用点。理由：单入口覆盖 HTTP 与 store 直调、同事务无竞态/部分写、与 B20-A Q1=A 先例一致、PATCH 行为字面零影响、diff 最小。
- **候选 B — store 内守卫 + 直接把 `offer` 并入共享 `_DELIVERED_STAGE_STATUSES`**：谓词无新增参数，所有调用点（含 PATCH）一并把 `closed terminal → offer` 视为受守卫转换；对无 application 的 never-delivered withdrawn/rejected→offer 的 PATCH 结果仍是 422（原 `validate_status_transition` 也 422），但 `detail` 从通用非法转移变为「从未投递…」文案（PATCH 文案微变）。理由：实现更少参数；代价是需 owner 接受并修订 B20-A 契约「PATCH 零影响/文案保持」口径及核对无既有断言锁定该边角文案（本轮未发现）。
- **候选 C — kanban router 前置校验，store 不设防（或后续再加）**：`api/routers/kanban.py:25-63` 预读 job/application，构造冲突结果或整批拒绝；需扩展 Allowed paths 到 `routers/kanban.py`；理由：router 可定制整体响应；代价：与 store 事务非原子、store 直调（S15）与测试仍可伪造、规则两份易漂移、与 PATCH 先例不一致、`missing-id`/租户/expected_status 逻辑重复。
- **推荐：候选 A**。若选 B/C，冻结前请更新 §4 Allowed paths、§5 AC3 与 §8 PATCH 影响说明。

### Q2 批量语义与响应结构：违规项逐项记什么？其余行是否照常？是否新增字段？

- **候选 A（推荐）— 逐项记现有 per-row `status:"conflict"` + `updated:false`，其余行照常，HTTP 200，不新增字段**：审计语「failed」映射到现有枚举 `conflict`（`schemas.py:335` 已有；`KanbanBulkStatusResultItem.error` `:337` 已存在）；违规行附 `job` 未变更投影与可读 `error` 文案（复用已有字段，Pydantic 已序列化 `error`，本轮 S10b 确认），不新增字段/枚举，`contracts/openapi-current.json` 零 diff；顶层 `updated` 只统计真正写入行、`total` 不变；混合批中合法行正常提交；与现有 expected_status/rejected 冲突契约（`test_kanban_transitions.py:1-13,145-182,336-370`）同形。理由：保持 ADR-0020 决定 8 与前端读取方式、最小契约面、调用方可按 `results[].status/updated` 判定，`error` 提供可操作原因。
- **候选 B — 整批 HTTP 422 拒绝（批内任一违规则不写入任何行）**：两阶段扫描，若存在违规行则返回 422 `detail`（或结构化列表），否则全部执行。理由：失败信号明确、无部分成功；代价：违反既有「stale expected_status 不是 409/整批失败而是 200 逐行 conflict」契约（`test_kanban_transitions.py:1-13,145-168` 直接锁定混合批部分成功），需改文档/测试/前端读取逻辑、幂等键缓存语义，且与 `rejected` 冲突行现有逐行行为不一致；不推荐。
- **候选 C — 逐行但新增响应结构/字段或请求 `revive`**：例如新增顶层 `failed`/`skipped` 计数、新增 item 状态 `"failed"` 或新错误字段/结构，或同时给 `KanbanBulkStatusRequest` 加 `revive: bool`（让批量支持显式重开）。理由：语义更显式/可扩展 revive；代价：需改 `src/resualign/api/schemas.py` 并重新生成 `contracts/openapi-current.json`（精确快照测试 `tests/contracts/test_contract.py:178-185`），冻结前必须预列这些 paths（`openapi-v1.json` 无 kanban bulk 预期零 diff；若增 schema/path 集合还需 `contracts/incremental/manifest.json`），并检查任何精确匹配 fixture/前端契约；新增 revive 还需复用 #226/#224 守卫与终态时间戳保留，属新能力，建议另开设计票。
- **推荐：候选 A**（`error` 文案是否保留可在冻结版明确；无论如何不新增字段/枚举）。若选 B/C，冻结前请更新 §4 Allowed paths、§5 AC2/§6 与 §8 影响评估。

### Q3 覆盖边界：只按 PATCH 同口径「closed terminal 且无投递事实」拒，还是收紧离开终态/delivered？rejected 同覆盖吗？

- **候选 A（推荐）— 同 PATCH 口径：closed terminal（withdrawn）+ 无 application + 目标 applied/interview/offer 才拒；delivered 现状保持**：never-delivered `withdrawn → applied/interview/offer`（中文别名同）均 per-row conflict；有 application 的 delivered 闭终态批量行为保持现状（S5–S8，含 delivered withdrawn→applied 200 append-only 及快照追加、→interview/offer 200 等）；`rejected` 的离开/进入继续由既有 `:3165-3194` 守卫处理（实测 S11 已阻断所有离开 rejected 的目标并保持无副作用；新谓词不改其行为），`rejected→rejected` 保留；目标覆盖 `offer` 避免 S2 伪造。理由：与 B20-A Q3=A 完全同源、不动任务给定 delivered 对照、只封闭真实伪造与假报路径，范围为窄。
- **候选 B — 收紧为 bulk 任何闭终态来源（withdrawn/rejected）离开到任意非自身目标一律 conflict**：包括 delivered withdrawn→applied/interview/offer、withdrawn→draft；更贴 ADR-0027「终态只能显式 revive 离开」，但改变 delivered bulk 现状（与 PATCH delivered withdrawn→applied append-only 200 出现批量/单条差异）、需要 owner 明确推翻默认对照并同步修改 §2.3 对照 AC/测试/前端影响说明，可能引发批量恢复/看板交互变化（前端目前把 backward 路径导向 bulk）。
- **候选 C — 最小只拒 never-delivered withdrawn → applied/interview（不扩展 offer，不碰其他）**：diff 最小且完全贴合 B20-A 现有目标集；但实测 S2（withdrawn→offer 伪造 application）仍可通过 bulk 触发，且 withdrawn→draft 等 FSM 旁路保留；属于遗留已知伪造入口，不推荐。
- **推荐：候选 A**。若选 B/C，请明确更新 §2.3/§5 AC4–AC5/§8 与既有对照口径（选 B 时一并决定 Q5）。

### Q4 legacy snapshot：bulk `withdrawn → applied` 写快照是否随本票停止，还是留 B20-C 统一裁决？

- **候选 A（推荐）— 本票只保证被拒路径不写快照；其余留 B20-C 口径统一裁决**：守卫在 append-only `:3201-3212` 之前返回，因此 never-delivered closed-terminal→applied 即使有定稿写入 0 条快照（AC 断言 snapshots 0）；既有允许的 delivered append-only `withdrawn→applied`（S5）与 `offer/interview/applied→applied`（S14）仍按现状追加 snapshot。若 B20-C 后续选择「窄修」抑制 revive/终态来源快照，须同时覆盖 PATCH `update_job` 与 bulk 的两处 snapshot 调用点（`:3201-3212`、`:3261-3275`）以保持口径一致；若 Q3 选 B（终态来源一律 conflict），bulk 终态来源的 snapshot 写入自然不再可达，可在 C 票注明 bulk 侧已闭合。理由：snapshot 策略与 ADR-0067 决策 4/ADR-0028 的冲突属 C 票已列裁决点，D 票不抢先定口径；避免 PATCH/bulk 单条与批量快照行为分叉。
- **候选 B — 本票顺手在 bulk append-only 对 closed-terminal source 抑制快照**：让 delivered withdrawn→applied 也不再追加 snapshot；理由：提前消除一条「终态来源写快照」；代价：PATCH 同场景仍写快照造成单条/批量分叉、需在本票定义快照抑制规则并与 C 票/ADR 裁决重复或冲突；需与 C 合并授权或 Q3=B 时才有清晰边界。
- **候选 C — 本票冻结 bulk 所有 applied 快照写入（含合法 draft→applied 首次投递与 append-only 重记）**：理由：最彻底符合 ADR-0067 决策 4 字面；代价：破坏 ADR-0028 现役投递快照功能、`tests/api/test_local_ingest_snapshots.py:295-407` 的口径（PATCH 侧）、前端快照抽屉读取；不是本票范围，不推荐。
- **推荐：候选 A**。

### Q5（额外，建议一并知悉）bulk 剩余 FSM 旁路（`withdrawn→draft`、`offer→interview`、`offer→draft`）是否纳入本票？

- **候选 A（推荐）— 不纳入本票，另开 FSM 对齐票**：本票只做项 4 终态/投递事实守卫（closed terminal 且无事实 → delivered 阶段 conflict）；S9/S9b/S9c 实测的 backward/离开终态非投递旁路保留现状，写入 §2.3 残余并另开票单独处理（需逐一决定 `withdrawn→draft`、`offer→interview/draft`、`offer→applied` append-only 是否与 PATCH 对齐）。理由：本票聚焦 P1/P2 伪造投递，避免把批量行为面扩大成全面 FSM 改造、影响前端与既有 bulk 契约。
- **候选 B — 本票同时补非 append-only 的 FSM 校验**：在 bulk 内对每行先做 `validate_status_transition(current, target, revive=False)`，仅为 `applied/interview/offer → applied` append-only 重记保留 carve-out；`withdrawn→draft`、`offer→interview/draft` 等变 conflict，S9/S9b/S9c 消失。理由：与 ADR-0027 完全一致；代价：修改更多未测试的 bulk 行为、需扩展 AC 与对照、前端 `main.js`/`job-hall.js` 冲突提示盲区影响扩大。
- **候选 C — 本票对所有行直接走完整 `validate_status_transition`（含 append-only）**：最严格；代价：把 `interview/offer/applied → applied` 重记也变 conflict，改变 bulk 现有合法/前端批量路径与 S14 行为，范围最大，不推荐。
- **推荐：候选 A**（若 owner 选 Q3=B，则已覆盖其中终态离开部分，可在冻结版注明并仍建议 `offer→interview/draft` 另票处理）。

---

## 11. 修订记录

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v1 草案 | 2026-12-16 | B20-D 只读勘察 worker 初稿（基线 `1d1b082513d8004d1878db50d956c89c4de2e54a`，含 B20-A `5677063` 共享谓词）：复现实测 S1–S15、现状 `file:line`、既有测试锁定行为、全量/子集基线（1554 passed/7 skipped；131 passed；15 collected）、候选修复面、Allowed paths、AC、验证命令、Forbidden、影响评估、owner Q1–Q5。**未冻结、未实现、未提交、未 push。** |
| v1.0 冻结 | 2026-12-16 | owner 裁决 Q1–Q5 全取推荐（A/A/A/A/A，item 219 事件 e3590）；状态行改已冻结；实现方开工，先单独提交冻结契约再实现 | owner 书面答复 item 219 |

---

## 12. 实施记录（2026-12-16，B20-D 项4）

- 开工基线：`origin/main` = `1d1b082513d8004d1878db50d956c89c4de2e54a`（含 B20-A `5677063` 共享谓词）；开工 `git status --short` 仅 `?? plans/b20-ra-adj4-contract.md`。
- owner 裁决：item 219 事件 e3590，Q1=A、Q2=A、Q3=A、Q4=A、Q5=A（全取推荐）；契约冻结版已由协调方写入，本实现未改 §1–§10 冻结文本。
- 提交：
  - `67b3eab` `docs(b20-d): 冻结项4修复契约 v1.0（Q1–Q5 owner 裁决全取推荐）`（仅 `plans/b20-ra-adj4-contract.md`，实现前单独提交）
  - `89b09bfc95796614a27f5951fcb8f1016289faa9` `fix(kanban): 拒绝从未投递闭终态批量伪造投递事实（B20-D 项4）`（生产 + 测试）
  - 本文档记录 commit：`docs(b20-d): 记录项4实施与验证证据`（仅 `plans/b20-ra-adj4-contract.md`）
- 分支：`shing26/b20-d-adj4`（从契约冻结 commit 切出）；变更均在 §4 Allowed paths。

### 12.1 实现摘要

- `src/resualign/job_library/__init__.py:509-545`：
  - 保留 `_CLOSED_TERMINAL_DELIVERY_STATUSES = {"withdrawn","rejected"}`、`_DELIVERED_STAGE_STATUSES = {"applied","interview"}`（PATCH 默认不变）；新增 `_BULK_GUARDED_DELIVERY_STATUSES = {"applied","interview","offer"}`（`:513`，Q1=A）。
  - `_is_closed_terminal_delivery_transition`（`:516-526`）与 `_closed_terminal_without_delivery_fact`（`:530-545`）增加可选 keyword-only `targets`（默认 `_DELIVERED_STAGE_STATUSES`），保持纯函数、无 IO；PATCH 调用点（`:568`、`:583`）未传 `targets`，行为/文案/异常路径零改动。
- `src/resualign/job_library/__init__.py::bulk_update_status`（`:3117` 起）：在既有读行/expected_status/离开 rejected/进入 rejected 守卫之后、append-only（`if canonical_status(status) == "applied" ...`，`now :3239`）与普通 UPDATE 分支之前新增逐行前置守卫（`:3202-3238`）：
  - 先判 `_is_closed_terminal_delivery_transition(canonical(row["status"]), status, targets=_BULK_GUARDED_DELIVERY_STATUSES)`；命中时在同一 `conn`/事务内查 `SELECT 1 FROM job_applications WHERE tenant_id=? AND job_id=? LIMIT 1` 得到 `has_application`，再经 `_closed_terminal_without_delivery_fact(..., has_application=..., targets=...)` 判定。
  - 判定为真：追加 `{job_id, updated: False, status: "conflict", job: self._row_to_library_job(row), error: "从未投递的岗位不能批量标记为已投递/面试中/已拿Offer；请使用记录投递或先重新打开为草稿"}` 并 `continue`；`error` 复用既有 schema 字段（无新字段/枚举）。不 UPDATE `library_jobs`、不调 `_insert_application_snapshot`、不调 `_sync_application_for_status`。
  - 其余行照常走既有 append-only/普通分支；router `kanban.py:66` 的顶层 `updated` 仅累加 `updated:true` 行，`total` 仍为去重后 id 数，HTTP 200 与幂等键缓存/重放路径不变。
  - `delivered` 对照（S5–S8）与 append-only 重记（S14）、合法前向/跳级（S13）、既有 rejected 守卫（S11）均未改；未改 router/schema/OpenAPI/`status_lifecycle.py`/前端/docs。
- 测试（未修改/弱化任何既有断言；新增 12 个用例实例）：
  - `tests/api/test_kanban_transitions.py:441-600`：新增 `_snapshots` helper；`test_bulk_never_delivered_withdrawn_to_interview_is_conflict`（`:442`）、`..._to_offer_is_conflict`（`:466`）、`..._to_applied_is_conflict_and_leaves_no_snapshot`（`:484`）、中文别名参数化 `("放弃","面试中")/("放弃","已投递")/("放弃","已拿Offer")`（`:518`）、混合批隔离 `test_bulk_mixed_batch_isolates_never_delivered_conflict`（`:541`）、delivered 对照 `test_bulk_delivered_withdrawn_controls_stay_unchanged`（`:571`）。
  - `tests/storage/test_job_applications.py:279-340`：新增 `test_bulk_update_status_rejects_closed_terminal_without_fact_at_store` 参数化 `target ∈ {applied,interview,offer}`（`:281`）、`test_bulk_update_status_dirty_rejected_without_fact_is_conflict_at_store`（`:313`，既有 rejected 守卫回归锁定，基线即绿）。

### 12.2 AC 对照

| AC | 结果与证据 |
| --- | --- |
| AC1 行为级红 | 实现 commit 之前（`HEAD=67b3eab`，源码等于基线 `1d1b082`）保存 `src/resualign/job_library/__init__.py` 实现 diff 后执行 `git checkout HEAD -- src/resualign/job_library/__init__.py`、保留新测试，运行 `tests/api/test_kanban_transitions.py tests/storage/test_job_applications.py` → **10 failed, 35 passed in 15.19s（exit 1）**。失败面：API 7 个（interview/offer/applied/别名 3 个参数/混合批；基线 200 + `updated:true`/伪造 application/快照）+ store 3 个 target 参数（基线 `updated:true`/写 application 或 snapshot）；失败断言为 `assert True is False` 等 §5 AC1 预期项。`git apply` 恢复实现后两文件 **45 passed**；对照与 dirty rejected 2 个用例基线即绿（不计行为级红）。 |
| AC2 拒绝语义 | 新增 API/store 用例断言 HTTP 200（`_bulk` 校验 status 200，非整批 422）、顶层 `updated==0`（混合批 `updated==1`、`total==3`）、`results[].updated is False`、`status=="conflict"`、`job` 投影为 `withdrawn`、`error` 含「从未投递」「记录投递」；无新字段/枚举；`missing-id` 仍 `not_found`。 |
| AC3 谓词复用与 PATCH 零影响 | bulk 判定调用 `_is_closed_terminal_delivery_transition` 与 `_closed_terminal_without_delivery_fact`（`targets=_BULK_GUARDED_DELIVERY_STATUSES`）；谓词纯函数无 IO；同 `conn` 查询事实源。PATCH 默认 `targets` 不变；`tests/api/test_job_applications_api.py`、`tests/storage/test_job_applications.py`（既有 #226/B20-A）、`tests/api/test_pipeline_board.py`、`tests/storage/test_status_lifecycle.py` 原样通过；`routers/jobs.py`、`status_lifecycle.py` 零 diff。 |
| AC4 投递事实判定 | 仅以 `job_applications` 行存在为事实（`SELECT 1 ... LIMIT 1`）；API/store 用例断言被拒行无 application/snapshot/funnel；dirty rejected 无 application 经既有 `:3165-3194` 守卫仍 conflict 且无副作用（store 用例 `:313` 通过）；`rejected → rejected` 既有测试（`tests/api/test_pipeline_board.py` 等）通过。 |
| AC5 delivered 与合法路径不回归 | 新增 `test_bulk_delivered_withdrawn_controls_stay_unchanged`：delivered `withdrawn→applied` 仍 200 append-only（岗位保持 withdrawn、application 保持 withdrawn、snapshot 1→2），delivered `withdrawn→interview` 仍 200（岗位/application interview）；既有 DRAG_CHAIN、draft→applied/interview/offer、append-only 重记、`offer` 状态、rejected 守卫、租户 not_found、幂等 replay 等 15+ 既有用例原样通过；全量 1566 passed。 |
| AC6 范围与契约 | `git diff --name-only origin/main` 仅 4 个 Allowed paths：`plans/b20-ra-adj4-contract.md`、`src/resualign/job_library/__init__.py`、`tests/api/test_kanban_transitions.py`、`tests/storage/test_job_applications.py`；敏感路径（`contracts`、`tests/fixtures/gate`、`gate.py`、`routers/kanban.py`、`routers/jobs.py`、`schemas.py`、`status_lifecycle.py`、`static`）零 diff；无 schema/迁移/列/数据清理。 |
| AC7 门禁与证据 | 见 12.3 全部 exit 0；全量 `1566 passed, 7 skipped` = 基线 1554 + 新增 12（8 API，含别名参数实例 3 + 4 store = 12）；`test_kanban_transitions.py` `23 tests collected` = 15 + 8；7 文件子集 `143 passed` = 131 + 12；coverage `89.43%` ≥85%。证据绑定实现 commit `89b09bfc95796614a27f5951fcb8f1016289faa9` + `git status --short` 为空（记录前工作树）。 |

### 12.3 验证命令与实测结果（实现 commit `89b09bf` + 本文档记录前工作树）

| 命令 | 结果 |
| --- | --- |
| `PYTHONPATH=src python -m pytest tests/ -q` | **1566 passed, 7 skipped in 557.34s (0:09:17)**（exit 0） |
| `PYTHONPATH=src python -m pytest tests/api/test_kanban_transitions.py tests/api/test_pipeline_board.py tests/api/test_alignment_persistence.py tests/api/test_job_applications_api.py tests/storage/test_job_applications.py tests/storage/test_status_lifecycle.py tests/contracts/test_contract.py -q` | **143 passed in 224.39s (0:03:44)**（exit 0） |
| `PYTHONPATH=src python -m pytest tests/api/test_kanban_transitions.py --collect-only -q` | **23 tests collected**（基线 15 + 新增 8） |
| `PYTHONPATH=src python -m pytest -n auto --cov=resualign --cov-report=term-missing --cov-fail-under=85 tests/` | **1566 passed, 7 skipped in 191.17s (0:03:11)；Total coverage: 89.43%，Required test coverage of 85% reached**（exit 0） |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | **All checks passed!**（exit 0） |
| `PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check` | **✓ 分层棘轮通过（违规 0 项，循环 0 项，api_module._ 站点 0 处）**（exit 0） |
| `npm install --prefix tests/frontend --no-audit --no-fund` + `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | **747 passed, 0 failed**（exit 0） |
| `node tests/frontend/imports-check.mjs` | **import graph OK**（exit 0） |
| 行为级红（回退 `src/resualign/job_library/__init__.py` 至 `67b3eab` 基线源码、保留新测试） | **10 failed, 35 passed in 15.19s**（exit 1；恢复后 45 passed） |
| `git diff --name-only origin/main` | 仅 4 个 Allowed paths：`plans/b20-ra-adj4-contract.md`、`src/resualign/job_library/__init__.py`、`tests/api/test_kanban_transitions.py`、`tests/storage/test_job_applications.py` |
| `git diff --name-only origin/main -- contracts tests/fixtures/gate src/resualign/gate.py src/resualign/api/routers/kanban.py src/resualign/api/routers/jobs.py src/resualign/api/schemas.py src/resualign/job_library/status_lifecycle.py src/resualign/static` | 空输出（敏感路径零 diff） |

### 12.4 约束与残余（如实披露）

- 本票按 Q1=A/Q2=A/Q3=A/Q4=A/Q5=A 实现：仅 store `bulk_update_status` 逐行前置守卫 + 共享谓词可选目标集（bulk 含 `offer`）；未改 PATCH 行为/文案、既有 rejected 守卫、`_sync_application_for_status` 非 bulk 语义、`status_lifecycle.py`、router、schema、OpenAPI、前端、docs/ADR；无迁移/新列/存量数据清理。
- delivered 对照现状保持：`withdrawn→applied` append-only 200 + snapshot 追加、`withdrawn→interview/offer` 200、`offer→applied` 200、`interview/offer→applied` 重记 200；其 application 状态/applied_at 漂移属 B20-B，legacy snapshot 口径属 B20-C，均未顺手修。
- Q5 FSM 旁路（`withdrawn→draft`、`offer→interview`、`offer→draft`）保留现状，另开对齐票；前端 `main.js` / `job-hall.js` 在 200 per-row conflict 时仍弹成功 toast 的 UX 盲区未改（另开票）。
- 拒绝路径零副作用：不写 `library_jobs` 行、不写 snapshot、不建 application、不改 funnel；bulk 仅在目标集命中时于同一事务 `conn` 多一次 `job_applications` 主键/唯一索引查询。

### 12.5 待办（按契约 §9）

- 开 PR（分支 `shing26/b20-d-adj4` → `main`），由 CI 重跑门禁；独立 `verifier` 全新会话重跑 §6 全部命令并核对 AC；人审四问留痕；owner 书面签收后合并（Implementer 不自行 merge/push main）。
