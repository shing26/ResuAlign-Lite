# B20-B — 有投递事实的 revive→applied 后 application 状态漂移与 applied_at 改写（契约已冻结 v1.0）

- 仓库：`shing26/ResuAlign-Lite`
- 缺陷票：B20-B（项 2，源自 `plans/b20-ra-adjacent-audit.md` 项 2「已投递岗位 `withdrawn`/`offer` revive→`applied` 后 application 状态漂移且 `applied_at` 被改成今天」；issue #226 相邻缺陷）
- 勘察基线（实测）：`origin/main` = **`9f599c72ad7ae35a80c2a228dd6cc107aadd02dd`**（`git fetch origin` 成功且无新提交；含 B20-A PR #236 merge `1d1b082` 与 B20-D PR #237 merge `9f599c72`）。本地 `HEAD` 与 `origin/main` 一致；开工 `git status --short` 为空；分支 `shing26/b20-b-contract-recon`；工作区 `D:\orca\workspaces\ResuAlign-Lite\bristlemouth`。
- 关联：`plans/b20-ra-adjacent-audit.md` 项 2（仓库外只读参考，未改动）、`plans/b20-ra-adj1-contract.md`（B20-A 契约 + §12 实施记录）、`plans/b20-ra-adj4-contract.md`（B20-D 契约 + §12 实施记录）、ADR-0027、ADR-0067（含 B6-RA 修订）、#224（rejected revive 对齐先例）、#226、B20-C（项 3，legacy snapshot）。
- 状态：**已冻结 v1.0（2026-12-16）。owner 裁决 Q1=A、Q2=A、Q3=A、Q4=A、Q5=A、Q6=A（全部取推荐，item 219 事件 e3603）。Q1=A store application 同步层按「job 活跃阶段 vs app 终态」对齐（upsert existing 分支为主 + `_sync_application_for_status` 共用纯 helper；不按 revive 标志分支；store 直调也覆盖）；Q2=A 仅 revive→applied 状态对齐（withdrawn/offer/rejected 来源；revive→interview 已对齐补回归锁；非 revive append-only 不改 job 状态故状态不动）；Q3=A existing 分支未显式传 `applied_at` 时保留原 date（空才 today），显式传仍覆盖（附带 S6/S7 非 revive append-only 与 S10 POST 无日期重记也从 today 变保留）；Q4=A 不触碰快照策略（revive 现有快照留 B20-C）；Q5=A existing 分支未显式传 channel（空串）时保留原 channel，显式传仍覆盖，`outcome_at` 维持 #224 保留历史值（附带 S6/S7/S9 渠道不再清空）；Q6=A 存量漂移行不回填/不迁移。实现方按本契约开工。**
- 实测方式：临时目录 + 临时 `RESUALIGN_DATA_DIR` / `RESUALIGN_LOG_DIR` / `RESUALIGN_SECRET_KEY_FILE` + 每场景独立临时 SQLite + `TestClient` / store 直调；未读取或写入真实 `data/`、真实日志与真实密钥（密钥仅由环境读取，未进入本契约或任何产物）。系统日期 `2026-12-16`，下文「今天」= `2026-12-16`。所有 `file:line` 为基线 `9f599c72` 实测行号（不照抄审计 `e4462e0` 快照；审计报告行号与本基线不同，已全部重新定位）。

> 基线局限说明：`git fetch origin` 成功（无错误输出），`origin/main` 停在 `9f599c72ad7ae35a80c2a228dd6cc107aadd02dd`，与本地 `HEAD` 一致，无降级。

---

## 1. 背景与纵切

### 1.1 背景

`plans/b20-ra-adjacent-audit.md` 项 2 实测：已投递（delivered，存在 `job_applications` 行）的岗位先进入 `withdrawn` 或 `offer`，再经 `PATCH /api/jobs/{id}` `{"status":"applied","revive":true}`（其 `revive` 语义按 ADR-0027/ADR-0067 保留终态时间戳）回到 `applied` 后：

- 岗位投影 `library_jobs.status` 变为 `applied`、`library_jobs.applied_at` 保留原投递日期（如 `2026-11-01`）；
- 事实源 `job_applications.status` 仍停在 `withdrawn` 或 `offer`（未跟随）；
- `job_applications.applied_at` 被无条件改写成今天（`2026-12-16`）；
- 本次复现实测还观察到：同一路径经 router 调用 `upsert_job_application(...)` 时未传 `channel`，existing 分支无条件写 `channel=''`，把原渠道清空；`outcome_at` 保留原值（#224 口径）。

这违反 ADR-0067 决策 1/2（`job_applications` 是唯一投递事实源、`library_jobs.status/applied_at` 是其投影，两者应同口径），并造成：

- `GET /api/jobs/{id}/application` 返回旧终态 status + 今天 applied_at + 空 channel；
- 投递漏斗 `GET /api/analytics/application-funnel` 的 per-row `status`、`applied_at`、`channel`、`interview_rate`、`offer_rate` 取 `job_applications`，与岗位/看板/时间线不一致；
- 岗位时间线 `job_timeline` 在 revive→applied 后仍输出 `投递结果：withdrawn` / `offer` 事件，且 `记录投递` 事件日期被改写为今天；
- `applicationSummaryHtml` 等前端渲染与漏斗表格展示旧 status/今天日期/空渠道。

与既往票/守卫的关系：

- **#224**：`upsert_job_application` existing 分支已对 `rejected → applied` 做 status 对齐，但只覆盖 `existing.status == "rejected"`，未覆盖 `withdrawn`/`offer`；且该分支仍改写 `applied_at`、清空 `channel`（本票 S5 实测）。
- **#226**：`_resolve_job_update_lifecycle` 的 `revive=True` 守卫只拒绝「从未投递（无 application）」的 reopen，有投递事实的 revive 仍放行；本票不改该守卫与 `#226` 错误文案。
- **B20-A（项 1）**：守卫只拒绝「closed terminal + 无 application」进入 applied/interview，以及 `applied_at`-only 隐式建行；delivered 行不走该拒绝分支。A 票契约 §1.1/§2.7/AC4 明确把 delivered 的 application status/applied_at 漂移留给 B20-B：
  - `plans/b20-ra-adj1-contract.md:186`「B20-B（项 2）：delivered `withdrawn/offer` revive→applied 后 application 状态仍停在 withdrawn/offer、`applied_at` 被改写；本票保持 delivered 现状，不修。」（草案行号以该文件为准）
  - `plans/b20-ra-adj1-contract.md:275-276`（AC4）「不要求本票修正其 status/applied_at 漂移——B20-B/审计项 2 另票」。
- **B20-D（项 4）**：bulk 守卫只拒绝「closed terminal + 无 application」的批量进入 applied/interview/offer；delivered bulk 对照保持现状（D 票契约 AC5 / S5–S8）。本票不改 `bulk_update_status`，也不得改变 D 票 delivered 对照行为。
- **B20-C（项 3）**：revive 路径写 legacy `application_snapshots` 的既有副作用（本票 S1/S2 基线 snapshots 0→1）不在本票处理，见 §10 Q4。

本票的核心口径（待 owner 按 §10 确认，不代答）：

- 修复应让有投递事实的显式 reopen 后 `job_applications` 状态与 `library_jobs` 当前活跃阶段一致；
- `applied_at` 应保留原投递日期还是改写为今天（Q3）；
- 对齐范围是仅 revive→applied、还是含 revive→interview / 非 revive delivered append-only（Q2）；
- 附带字段（channel / outcome_at）与存量已漂移行（Q5/Q6）；
- 快照（Q4）与落点（Q1）。

### 1.2 纵切（当前调用链，基线 `9f599c72` 行号）

#### 路径 A：delivered `withdrawn`/`offer` —revive→ `applied`（主缺陷）

```
PATCH /api/jobs/{id} {"status":"applied","revive":true}
  └─ api/routers/jobs.py:824-874 update_library_job
       ├─ :827-833 解析 timeline extras（未传 applied_at 时为 None）
       ├─ :835 update_job(..., status="applied", revive=True, applied_at=None)
       │    └─ job_library/__init__.py:2031-2138 update_job
       │         ├─ :2100 _collect_job_update_fields(locals())（含 status/applied_at 等）
       │         ├─ :2108 _validate_job_update（:451-452 canonicalize status）
       │         ├─ :2109-2113 _resolve_job_update_lifecycle(..., revive=True)
       │         │    └─ :549-642
       │         │         ├─ :582 target_status=canonical("applied")
       │         │         ├─ :583-603 #226/B20-A 守卫：exists application → 不触发
       │         │         ├─ :604-615 append-only 分支要求 not revive → 跳过
       │         │         ├─ :617-621 validate_status_transition(withdrawn/offer, applied, revive=True)
       │         │         │    └─ status_lifecycle.py:62-85，:79-80 放行 terminal→non-terminal
       │         │         ├─ :622-633 status_lifecycle_fields：
       │         │         │    └─ status_lifecycle.py:167-171 applied_at 取 provided/current.applied_at/today
       │         │         │       （current.applied_at 如 2026-11-01 → 岗位 projected applied_at 保留）
       │         │         └─ :636-638 revive + current terminal → pop offer_at/rejected_at（保留历史时间戳）
       │         ├─ :2124-2137 _persist_job_update
       │         │    └─ :2140-2240
       │         │         ├─ :2156-2158 should_snapshot = append_only_snapshot or canonical(status)=="applied" → True
       │         │         └─ :2219-2237 有 final_draft 时 _insert_application_snapshot（:1775+）→ legacy snapshot
       │         └─ 返回 job（status=applied，applied_at 保留，offer_at/rejected_at 按 revive 保留）
       ├─ :846-856 target_status="applied" ∈ post_delivery → sync_status="applied"
       ├─ :859-863 application = upsert_job_application(user, job_id, applied_at=applied_at or None)
       │    └─ job_library/__init__.py:2760-2854 upsert_job_application
       │         ├─ :2777-2778 applied = (applied_at or "").strip() or today（本请求 applied_at=None → today）
       │         ├─ :2782-2786 读 job（此时 status 已 applied、applied_at 仍 2026-11-01）
       │         ├─ :2792-2796 查 existing application
       │         └─ :2810-2835 existing 分支
       │              ├─ :2811 current_status = canonical_status(job["status"]) = "applied"
       │              ├─ :2812-2824 仅当 existing.status=="rejected" 且 current∈active 才改 status
       │              │    → existing=withdrawn/offer 不命中
       │              ├─ :2825-2835 无条件 UPDATE version/sha/channel/applied_at/notes：
       │              │    channel=channel.strip()（router 未传 → ""），applied_at=applied（today），
       │              │    notes=notes or existing.notes
       │              └─ :2836-2848 job.applied_at 已非空不回填；current=applied 不在 ("",draft,未投递)
       └─ :872-873 application 非 None → 200
```

结果（S1/S2 实测）：job `applied`、job `applied_at=2026-11-01`；application 仍 `withdrawn`/`offer`、`applied_at=2026-12-16`、`channel=""`、`outcome_at` 保留。

#### 路径 B：delivered `withdrawn`/`offer` —revive→ `interview`（对照，当前已对齐）

```
PATCH /api/jobs/{id} {"status":"interview","revive":true}
  └─ update_job（同上 validate/status_lifecycle_fields；status=interview）
  └─ jobs.py:846-856 sync_status="interview"
  └─ jobs.py:865-867 sync_job_application_status(user, job_id, "interview")
       └─ job_library/__init__.py:2727-2758
            └─ :2626-2725 _sync_application_for_status(existing 分支)
                 ├─ :2699-2714 保留 existing.applied_at（existing.applied_at or applied）
                 ├─ :2715-2719 target∈("interview","offer") → status=target；outcome_at 保留
                 └─ :2721-2725 UPDATE
```

实测 S3/S4：application `status=interview`、`applied_at=2026-11-01` 保留、`outcome_at`/`channel` 保留。故本票的漂移是 **`applied` 目标专用**。

#### 路径 C：非 revive delivered `withdrawn`/`offer` → `applied`（A 票对照，200 append-only）

```
PATCH /api/jobs/{id} {"status":"applied"}（revive 缺省 False）
  └─ _resolve_job_update_lifecycle :604-615
       not revive and target=="applied" and current!="draft" → return (True, snapshot_applied_at, True)
  └─ update_job :2116-2118 skip_status=True（岗位 status 不写，保持 withdrawn/offer）
  └─ _persist_job_update :2156-2158 should_snapshot=True（append_only_snapshot）
  └─ router :846-856 sync_status="applied"
       └─ jobs.py:859-863 仍调用 upsert_job_application
            └─ :2782-2786 读到的 job 仍为 withdrawn/offer
            └─ :2810-2835 existing 分支：:2812-2824 仅 rejected 对齐 → 不命中；
               :2825-2835 仍写 channel=""、applied_at=today
```

实测 S6/S7：job 保持 `withdrawn`/`offer` 且 job `applied_at=2026-11-01`；application 保持 `withdrawn`/`offer` 但 `applied_at` 被写成今天、`channel` 被清空；有定稿时 snapshots 0→1（快照属 B20-C）。A 票 AC4 只锁 200/岗位保持终态/application 唯一 1 行/funnel 计数不变，并把 status/applied_at 漂移归类给 B20-B。

#### 路径 D：delivered `rejected` —revive→ `applied`（#224 既有对齐）

```
PATCH /api/jobs/{id} {"status":"rejected","revive":true} 场景下改为 applied
  └─ 同路径 A；upsert_job_application :2812-2824 命中 existing.status=="rejected"
       → 只 UPDATE status=job 当前状态（applied/interview/offer），保留 outcome_at
  └─ 随后 :2825-2835 仍把 applied_at 改为 today、channel 清空
```

实测 S5：job `applied`；application `applied`、`outcome_at=2026-12-07` 保留、`applied_at` 今天、`channel=""`。

#### 路径 E：无投递事实守卫与 B20-D bulk 守卫（本票不改）

- `_resolve_job_update_lifecycle:567-581`（`applied_at`-only）、`:583-603`（显式 status 的 `closed terminal + no application`）→ `StatusTransitionError` → `jobs.py:836-839` 422；#226 revive 文案 `:594-597`「从未投递的岗位不能重新打开为已投递/面试中；请使用记录投递或先重新打开为草稿」保持不变。
- `bulk_update_status`（`:3117+`）的 B20-D 逐行前置守卫（`:3202-3238`，`_is_closed_terminal_delivery_transition` / `_closed_terminal_without_delivery_fact` + `targets=_BULK_GUARDED_DELIVERY_STATUSES`）只拒绝 never-delivered closed terminal；delivered bulk 对照继续走 append-only（`:3259` `_sync_application_for_status` 传更新前 `row`）或普通分支（`:3320`）。本票不改 bulk。

#### 路径 F：store 直调 `update_job(..., revive=True)`

`update_job`（`:2031-2138`）只写 `library_jobs`，**不调用**任何 application 同步；同步职责在 router（`jobs.py:859-867`）。实测 S8：store 直调 revive 后 job `applied`，application 原样 `withdrawn`/`applied_at=2026-11-01`/`channel=官网`。因此 Q1 若说「store 内对齐」，落点是 application-sync store 方法（`upsert_job_application` / `_sync_application_for_status`），不是 `update_job` 本身；若要改变 `update_job` 的职责需另评估（见 §10 Q1）。

---

## 2. 现状（全部 `file:line` / 实测，基线 `9f599c72`）

### 2.1 状态机、字段与显式 revive 语义

- `src/resualign/job_library/status_lifecycle.py:25-34` `DELIVERY_TRANSITIONS`：`draft → {draft, applied, interview, offer, withdrawn}`；`applied → {applied, interview, offer, withdrawn, rejected}`；`interview → {interview, offer, withdrawn, rejected}`；`offer → {offer, withdrawn}`；`withdrawn → {withdrawn}`；`rejected → {rejected}`。
- `status_lifecycle.py:36` `TERMINAL_DELIVERY_STATUSES = {"offer", "withdrawn", "rejected"}`；`:62-85` `validate_status_transition(..., revive=True)` 在 `:79-80` 只额外放行「终态 → 非终态」。因此 delivered `withdrawn`/`offer`/`rejected` → `applied`（或 `interview`）在 `revive=True` 下合法。
- `status_lifecycle.py:130-194` `status_lifecycle_fields`：
  - `:167-171` target `applied`：`applied_at = provided or current.applied_at or today`，并清 `offer_at/rejected_at/interview_stage`；revive 时调用方随后 `__init__.py:636-638` 把 `offer_at`/`rejected_at` 从 lifecycle 结果中 pop 掉，保留历史。
  - `:173-177` target `interview` 同上保留 applied_at 并清 offer/rejected；`:179-184` offer；`:186-192` withdrawn/rejected 写 rejected_at。
- `job_applications` 表结构（`src/resualign/job_library/__init__.py:1214-1229`）：`application_id` PK、`tenant_id/job_id` `UNIQUE`、`version_id/final_draft_version/draft_sha256` 证据绑定、`channel TEXT NOT NULL DEFAULT ''`、`applied_at TEXT NOT NULL`、`status TEXT NOT NULL DEFAULT 'applied'`、`outcome_at TEXT`、`notes`、`created_at/updated_at`。状态词表 `_APPLICATION_STATUSES`（`workspace.py`/store）为 `applied/interview/offer/rejected/withdrawn`；`job_applications.status` 存 canonical 英文值。
- `src/resualign/api/schemas.py:78-106` `JobUpdateRequest`：`revive: bool = False` 在 `:103-106`；请求体无「跳过同步」字段。`schemas.py:623-629` `JobApplicationCreateRequest`（`channel=""`、`applied_at=None`、`notes=""`）；`:631-637` `JobApplicationOutcomeRequest`（status 枚举 + outcome_at + notes）。
- `docs/adr/0067-job-application-spine.md:19-38`：决策 1 新增 `job_applications`（唯一投递事实源字段），决策 2 `library_jobs.applied_at / status` 是投影、状态映射，决策 3 投递绑定定稿，决策 4 legacy `applications`/`application_snapshots` 冻结（B6-RA 修订 `:61-65`）。`docs/adr/0027-delivery-loop-job-single-source.md:24-28`：`revive=True` 显式重新打开，从终态回非终态并保留终态时间戳。
- #224 先例：`tests/api/test_job_applications_api.py:352-380` `test_revive_rejected_job_to_applied_aligns_application` 锁定 rejected revive→applied 后 application status=`applied`。

### 2.2 关键实现位置与缺口

| 位置（基线 `9f599c72`） | 现状 | 与本缺陷关系 |
| --- | --- | --- |
| `src/resualign/job_library/__init__.py:2760-2854` `upsert_job_application` | `:2777-2778` 无显式日期时 `applied=today`；`:2810-2835` existing 分支仅 `:2812-2824` 对 `rejected` 对齐 job 当前 active 状态；`:2825-2835` 无条件写 `channel=channel.strip()`（router 不传 → `""`）与 `applied_at=applied`（today）；`outcome_at` 保持原值 | **主缺口**：withdrawn/offer 的 status 不对齐；applied_at 被改写今天；channel 被清空（本票新增观测，见 Q5） |
| `:2626-2725` `_sync_application_for_status` | existing 分支 `:2699-2725`：`:2712` 保留 existing.applied_at；`:2715-2719` 仅 target `interview/offer` 写 status（applied 不写）；`withdrawn/rejected` branch `:2650-2665` | router applied 路径不经此函数，所以非主缺口；但 store 直接以 `applied` 调用时也不会对齐（Q1 候选 1 可统一 helper） |
| `:2727-2758` `sync_job_application_status` | 查 job 后调 `_sync_application_for_status`，返回 app 行 | router 在 `jobs.py:865-867` 对非 applied post-delivery 状态调用；revive→interview 已对齐（S3/S4） |
| `src/resualign/api/routers/jobs.py:824-874` `update_library_job` | `:835` 先 `update_job`；`:836-839` `UserStoreError→422`；`:846-856` 计算 `sync_status`；`:859-863` `sync_status=="applied"` 调 `upsert_job_application(applied_at=applied_at or None)`（不传 channel/notes）；`:865-867` 其余调 `sync_job_application_status`；`:872-873` 非 withdrawn/rejected 返回 None → 404 | 同步职责所在；drift 由 `:861-863` 未传日期/渠道 + upsert existing 分支导致 |
| `:731-750` `record_job_application`（`POST /api/jobs/{id}/application`） | 调 `upsert_job_application(channel=req.channel, applied_at=req.applied_at, notes=req.notes)` | 显式 记录投递 路径；未传日期时 `:2778` 也会把既有行的 applied_at 改今天（S10） |
| `:753-760` `GET /api/jobs/{id}/application` | 直接返回 `get_job_application`（`:2529-2540`）原始行 | 漂移直接暴露给 API/前端 |
| `:725-728` `/api/analytics/application-funnel` → `api/services/application_funnel.py:14-53` | `:18` 遍历 `list_job_applications`（`:2583-2592`，按 applied_at DESC）；`:30,34` row 取 application.applied_at/status；`:38` interviews=status∈(interview,offer)；`:39` offers=status==offer；`:40-48` rates | 漂移导致漏斗行 status/applied_at/channel 与岗位不一致、interview_rate/offer_rate 虚高（S2/S11） |
| `:2909-2979` `job_timeline` | `:2957-2977` 读 application；`:2964` detail 取 application.applied_at；`:2971-2977` 当 `application.status != "applied"` 追加 outcome 事件「投递结果：<status>」 | revive→applied 后仍输出旧终态 outcome（S1）且记录投递日期显示今天 |
| `src/resualign/api/routers/dashboard.py:106-124,149-165` `_job_funnel_stage` / KPI | 峰值取 `library_jobs.status_canonical` + `applied_at` + `offer_at`；不看 application.status | revive 保留 job `offer_at`/`applied_at` → dashboard 历史峰值在修复前后都不变（S2/S11：applied=interview=offer=1）；与漏斗按 application.status 的当前状态口径存在既有双口径差异 |
| `src/resualign/api/routers/review.py:131-134` | `stage_distribution` 取 `canonical_status(job["status"])` | S11 revive 后 `{'applied': 1}`；不受 application.status 影响 |
| `src/resualign/static/app/format.js:4715-4733` `applicationSummaryHtml`、`:4784+` `funnelHtml`、`:2258-2269` `jobFunnelStage`、`job-hall-model.js:154-161` `peakStage` | 应用摘要/漏斗表读 application.status/applied_at/channel；看板峰值读 job 时间戳 | 前端无需改代码；status/applied_at/channel 对齐后自动展示新值；漏斗 offer_rate 与看板历史峰值在 revive 后可能不同（见 §8） |
| `:549-642` `_resolve_job_update_lifecycle` | `:567-581` applied_at-only 守卫；`:583-603` closed terminal 无 application 守卫（#226/B20-A）；`:604-615` append-only；`:617-621` validate | 本票不改；#226/A 文案与 422 保持 |
| `:2140-2240` `_persist_job_update` | `:2156-2158` `should_snapshot = append_only_snapshot or status=="applied"`；`:2219-2237` 有定稿写 legacy snapshot | 本票不改（Q4=A，B20-C 负责） |
| `:3117+` `bulk_update_status` | `:3202-3238` B20-D 守卫；`:3245`/`:3259` append-only 快照 + 用更新前 `row` 调 sync；`:3306`/`:3320` 普通分支 | 本票零改动；D 票 delivered 对照（含 status 保持终态）必须不回归 |
| `:2529-2540` `get_job_application`；`:2542-2581` `application_funnel_counts` | 唯一 application 行读取 / counts.applications=COUNT(*) | 本票对齐只 UPDATE existing 行，不增删行；counts 不变 |

### 2.3 复现路径（实测，隔离临时 SQLite + `TestClient`，日期 `2026-12-16`）

> 实测方式：每场景独立临时 SQLite + 独立替换 `api_module._jobs` 等 store（`JobRegistry/UserStore/MasterResumeStore/ApplicationStore/JobLibraryStore/SettingsStore`），临时 `RESUALIGN_DATA_DIR/RESUALIGN_LOG_DIR/RESUALIGN_SECRET_KEY_FILE`；`_PERSONAL_MODE=True`、tenant=`local`。未触碰真实 `data/`、日志与密钥。下表「今天」= `2026-12-16`；`app` 指 `GET /api/jobs/{id}/application` 返回的 `job_applications` 行字段子集（status/applied_at/outcome_at/channel/final_draft_version）。

| # | 操作序列 | 基线实测结果（`9f599c72`） |
| --- | --- | --- |
| S1 | 新建 job → 保存定稿（v1）→ `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /application {"status":"withdrawn"}` → `PATCH /jobs/{id} {"status":"applied","revive":true}` | 前置：job `withdrawn`/`applied_at=2026-11-01`；app `withdrawn`/`applied_at=2026-11-01`/`outcome_at=2026-12-16`/`channel=官网`/`version=1`；snapshots 0。revive **200**：job **`applied`**、`applied_at=2026-11-01`、`offer_at=null`、`rejected_at=null`；app **仍 `withdrawn`**、**`applied_at=2026-12-16`**、`outcome_at=2026-12-16`、**`channel=""`**、version 1；**snapshots 0→1**；funnel 行 status=withdrawn、applied_at=2026-12-16、channel=""，rates draft 1.0/applied 1.0/interview 0.0/offer 0.0；timeline 末尾事件 `outcome / 投递结果：withdrawn / 2026-12-16`（记录投递 detail 日期为 2026-12-16） |
| S2 | 新建 → 保存定稿 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /jobs/{id} {"status":"offer","offer_at":"2026-11-15"}` → `PATCH /jobs/{id} {"status":"applied","revive":true}` | 前置：job `offer`/`applied_at=2026-11-01`/`offer_at=2026-11-15`；app `offer`/`applied_at=2026-11-01`/`outcome_at=2026-12-16`/`channel=官网`；snapshots 0。revive **200**：job **`applied`**、`applied_at=2026-11-01`、`offer_at=2026-11-15`（保留）；app **仍 `offer`**、**`applied_at=2026-12-16`**、`outcome_at=2026-12-16`、**`channel=""`**；snapshots 0→1；funnel 行 status=offer、applied_at=2026-12-16，**rates interview_rate=1.0、offer_rate=1.0**；dashboard kpi `{applied:1, interview:1, offer:1}` |
| S3 | 新建（无定稿）→ `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /application {"status":"withdrawn"}` → `PATCH /jobs/{id} {"status":"interview","revive":true}` | **200**；job `interview`、applied_at=2026-11-01；app **`interview`**、applied_at=2026-11-01、outcome_at=2026-12-16、channel=官网；funnel 行 status=interview、interview_rate=1.0（已对齐，无漂移） |
| S4 | 新建 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /jobs/{id} {"status":"offer","offer_at":"2026-11-15"}` → `PATCH /jobs/{id} {"status":"interview","revive":true}` | **200**；job `interview`、applied_at=2026-11-01、offer_at=2026-11-15（保留）；app **`interview`**、applied_at=2026-11-01、outcome_at=2026-12-16、channel=官网；funnel 行 status=interview（已对齐） |
| S5 | 新建 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /application {"status":"rejected","outcome_at":"2026-12-07"}` → `PATCH /jobs/{id} {"status":"applied","revive":true}`（#224 对照） | 前置 app `rejected`/applied_at=2026-11-01/outcome_at=2026-12-07/channel=官网。revive **200**；job `applied`/applied_at=2026-11-01；app **`applied`**（#224 对齐）、**`applied_at=2026-12-16`**、outcome_at=2026-12-07（保留）、**`channel=""`** |
| S6 | 新建 → 保存定稿 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /application {"status":"withdrawn"}` → 非 revive `PATCH /jobs/{id} {"status":"applied"}`（A 票对照） | **200**；job **保持 `withdrawn`**、applied_at=2026-11-01；app **保持 `withdrawn`**、**`applied_at=2026-12-16`**、`outcome_at=2026-12-16`、**`channel=""`**；snapshots **0→1** |
| S7 | 新建 → 保存定稿 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /jobs/{id} {"status":"offer","offer_at":"2026-11-15"}` → 非 revive `PATCH /jobs/{id} {"status":"applied"}` | **200**；job **保持 `offer`**、applied_at=2026-11-01、offer_at=2026-11-15；app **保持 `offer`**、**`applied_at=2026-12-16`**、`channel=""`；snapshots **0→1** |
| S8 | store 直调：`POST /application`（channel 官网、2026-11-01）→ `update_job_application_outcome(...,"withdrawn")` → `update_job(..., status="withdrawn", rejected_at="2026-11-20")` → `update_job(..., status="applied", revive=True)` | 不抛错；job `applied`、applied_at=2026-11-01、rejected_at=2026-11-20；**app 行完全未动**：`withdrawn`/applied_at=2026-11-01/outcome_at=2026-12-16/channel=官网（证明 `update_job` 不负责 app 同步） |
| S9 | 新建 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /application {"status":"withdrawn"}` → `PATCH /jobs/{id} {"status":"applied","revive":true,"applied_at":"2026-10-01"}` | **200**；job `applied`/applied_at=**2026-10-01**；app 仍 `withdrawn`（status 漂移）、applied_at=**2026-10-01**（显式日期传入 upsert，覆盖原日 2026-11-01）、outcome_at=2026-12-16、`channel=""` |
| S10 | 新建 → `POST /application {"channel":"官网","applied_at":"2026-10-28"}` → `POST /application {"channel":"平台"}`（无 applied_at） | **200**；app 仍 1 行、`channel=平台`、**`applied_at=2026-12-16`**（无日期重记把原日期 `2026-10-28` 覆盖为今天；Q3 影响面） |
| S11 | 新建 → `POST /application`（2026-11-01）→ `PATCH /jobs/{id} {"status":"offer","offer_at":"2026-11-15"}` → 记录 before → `PATCH /jobs/{id} {"status":"applied","revive":true}` → 记录 after（消费者影响） | dashboard kpi before=after=`{applied:1, interview:1, offer:1}`（job 时间戳保留，历史峰值不变）；funnel rates before=after=`{interview_rate:1.0, offer_rate:1.0}`（application.status 仍 offer）；after app=`offer`/applied_at=2026-12-16；`GET /api/review` `stage_distribution={'applied': 1}`（读 job status） |

**本轮实测结论**：

- 主缺陷按基线复现：delivered `withdrawn`/`offer` revive→applied 后 application.status 不跟随，`applied_at` 改为今天，`channel` 清空；有定稿时 revive 仍写 1 条 legacy snapshot（B20-C）。
- `revive→interview` 现状已对齐（S3/S4），store 直调 `update_job` 不触达 app（S8），显式 `applied_at` 会在 S9 同时写 job 与 app。
- 非 revive delivered append-only（S6/S7）保持岗位终态不变，但 `applied_at`/`channel` 同样被 upsert 改写（A 票留给 B20-B 的 date drift，需 Q2/Q3 明确是否一并处理）。
- 看板历史峰值（job 时间戳）与漏斗当前状态（application.status）是两套口径：修复 status 后漏斗 `offer_rate/interview_rate` 会下降，而 dashboard 历史峰值因 revive 保留 `offer_at` 不变（S11）；属于既有双口径差异，需 owner 知悉。

### 2.4 既有测试与锁定行为

| 测试（基线行号） | 锁定的语义 | 本票影响 / 约束 |
| --- | --- | --- |
| `tests/api/test_job_applications_api.py:524-546` `test_revive_delivered_withdrawn_keeps_existing_application`（参数 `applied`/`interview`） | #226：delivered withdrawn revive 仍 200、job status==target、application 仍存在（200）、仅 1 行、funnel 1 | **只断言存在/数量，不断言 application.status/applied_at/channel**；不锁死漂移，修复后仍应通过 |
| `tests/api/test_job_applications_api.py:352-380` `test_revive_rejected_job_to_applied_aligns_application` | #224：rejected revive→applied 后 application.status=="applied" | 必须继续通过；Q3/Q5 后 applied_at/outcome_at/channel 断言由新用例补（不改既有断言） |
| `tests/api/test_job_applications_api.py:732-754` `test_patch_non_revive_delivered_withdrawn_to_applied_stays_append_only` | A 票 AC4：非 revive delivered withdrawn→applied 仍 200、job 保持 withdrawn、application 200 且唯一、funnel 1 | 必须继续通过；未断言 application.status/applied_at/channel |
| `tests/api/test_job_applications_api.py:757-779` `test_patch_applied_at_only_delivered_withdrawn_stays_allowed` | A 票 AC4：delivered withdrawn 上 `applied_at`-only 200、job.applied_at 更新 2026-11-02、app 唯一、funnel 1 | 必须继续通过；未断言 app.applied_at；显式日期应继续覆盖 |
| `tests/api/test_job_applications_api.py:467-521`（#226 两用例）、`:552-730`（B20-A 用例） | never-delivered revive/非 revive/applied_at-only 均 422 + 无副作用；中文别名；dirty rejected；清空放行 | 本票零改动，必须原样通过；错误文案不变 |
| `tests/api/test_pipeline_board.py:337-358` `test_patch_status_revive_allows_terminal_to_nonterminal` | draft→offer（写 offer_at 2026-08-10）→ revive applied 200，job applied、offer_at 保留 | 必须继续通过；未断言 application（修复后 app status 由 offer→applied 属预期） |
| `tests/api/test_pipeline_board.py:360-379` `test_patch_status_revive_rejects_non_terminal_backward` | revive 只解锁 terminal→non-terminal（interview→applied 仍 422） | 必须继续通过 |
| `tests/api/test_pipeline_board.py:382-407` `test_patch_status_revive_from_withdrawn` | record→withdrawn→revive interview 200，job interview、rejected_at 保留 | 必须继续通过；app 已为 interview |
| `tests/api/test_pipeline_board.py:296-313` `test_patch_applied_from_interview_appends_without_downgrade` | interview→applied 非 revive append-only，job 保持 interview | 必须继续通过；upsert 对齐条件不得把 job 仍 interview 的场景改坏（也不改 job status） |
| `tests/storage/test_job_applications.py:120-141` `test_revive_delivered_withdrawn_is_allowed_at_store` | store 直调 `update_job(..., revive=True)` 允许，job target、rejected_at 保留、app 存在 1 行 | 只测 `update_job`，未断言 app status；本票不把同步塞进 `update_job`，保持通过 |
| `tests/storage/test_job_applications.py:34-55` `test_record_application_binds_version_and_projects_state` | 首次 upsert 显式 applied_at 2026-10-28/channel 官网；第二次 upsert 无日期传 `channel="平台"` 只断言同 id、channel=平台、1 行 | **未断言第二次 applied_at**；Q3=A 保留原日期不会破坏该测试 |
| `tests/api/test_application_funnel_api.py:46-127` | funnel counts/rows/rates 与 outcome 状态映射（applied/interview/rejected/withdrawn） | 必须继续通过；新增 revive 对齐后的 row/rate 断言放本文件新用例 |
| `tests/api/test_timeline_followup.py:87-127` | draft 上 applied_at 设置/清空/省略语义 | 必须继续通过；本票不触碰 draft/clear 语义 |
| `tests/storage/test_status_lifecycle.py:215-333` | 纯 FSM：withdrawn→applied 非 revive 非法、revive 放行等 | 本票不改 status_lifecycle.py，必须继续通过 |
| `tests/api/test_local_ingest_snapshots.py:295-407` | 正常投递冻结/追加快照、legacy 无快照、删除级联 | 本票不改快照，必须继续通过 |
| `tests/api/test_kanban_transitions.py:441-605`（B20-D 新增）、`:126-418` 既有 | bulk 守卫、delivered 对照（withdrawn→applied 岗位/application 保持 withdrawn；withdrawn→interview 对齐；offer→applied 保持 offer）、append-only 重记 | 本票不改 bulk/同步语义，必须原样通过 |
| `tests/api/test_alignment_persistence.py:168-244` | bulk 单事务/幂等/限制 | 继续通过 |
| `tests/contracts/test_contract.py:134-176,178-185,187-244` | OpenAPI golden 增量检查、`openapi-current.json` 精确相等、manifest 差异 | 推荐方案零 schema/路由变更，必须零 diff；若候选需改 schema 必须同 PR 更新快照并预列 Allowed paths |
| `tests/frontend/application-funnel.test.mjs`、`application-timeline.test.mjs`、`tests/frontend/dom/*` | 前端渲染 application.status/applied_at/channel 与漏斗 | 前端零 diff；继续通过 |

> 结论：**没有任何既有测试断言「revive 后 application.status 保持旧终态」或「applied_at 被改写为今天/渠道清空」**；既有测试只锁 200/存在/唯一/漏斗计数/岗位状态，因此推荐修复预计无需修改任何既有断言（新增断言另起用例）。

### 2.5 测试基线（本轮实测，基线 `9f599c72`，2026-12-16）

```bash
# 相关文件子集（本轮实跑，exit 0）
PYTHONPATH=src python -m pytest \
  tests/api/test_job_applications_api.py \
  tests/api/test_pipeline_board.py \
  tests/storage/test_job_applications.py \
  tests/storage/test_status_lifecycle.py \
  tests/api/test_application_funnel_api.py \
  tests/api/test_timeline_followup.py \
  tests/api/test_kanban_transitions.py \
  tests/contracts/test_contract.py -q
# 实测：136 passed in 115.30s (0:01:55)

# 全量后端基线（本轮实跑，含 B20-A/B20-D 合入后的 main）
PYTHONPATH=src python -m pytest tests/ -q
# 实测（本轮，base 含 B20-A `1d1b082` / B20-D `9f599c72`）：1566 passed, 7 skipped in 497.53s (0:08:17)，exit 0

# 各相关测试文件本轮收集计数（PYTHONPATH=src python -m pytest <file> --collect-only -q）
# tests/api/test_job_applications_api.py      -> 34 tests collected
# tests/api/test_pipeline_board.py            -> 12 tests collected
# tests/storage/test_job_applications.py      -> 22 tests collected
# tests/storage/test_status_lifecycle.py      -> 26 tests collected
# tests/api/test_application_funnel_api.py    ->  3 tests collected
# tests/api/test_timeline_followup.py         ->  8 tests collected
# tests/api/test_kanban_transitions.py        -> 23 tests collected
# tests/contracts/test_contract.py            ->  8 tests collected
# tests/api/test_local_ingest_snapshots.py    -> 11 tests collected
```

> 契约要求：实现完成后全量通过数 **≥ 基线通过数 + 本票新增用例数**，skipped 不高于基线（预期 7）；相关文件既有用例计数只增不减（尤其 `test_job_applications_api.py` ≥34、`test_pipeline_board.py` ≥12、`test_kanban_transitions.py` ≥23、`test_application_funnel_api.py` ≥3、`tests/storage/test_job_applications.py` ≥22）。实现阶段必须现场重跑 §6 并记录新数字，不引用本快照代替实现后证据。

### 2.6 消费者与影响面事实（供 Q2/Q3 决策）

1. **事实源读取 API**
   - `GET /api/jobs/{id}/application`（`jobs.py:753-760`）直接返回 `job_applications` 原始行：基线 revive→applied 后返回 `status=withdrawn/offer`、`applied_at=2026-12-16`、`channel=""`（S1/S2）。
   - `GET /api/jobs/{id}/timeline`（`jobs.py:785-793` → `job_timeline:2909-2979`）：`application.status != "applied"` 时追加 `outcome` 事件（`:2971-2977`）；记录投递 detail 用 `application.applied_at`（`:2964`）。S1 revive→applied 后时间线末尾仍为「投递结果：withdrawn」（且日期 2026-12-16）。
2. **投递漏斗**
   - `application_funnel.py:14-53`：`rows[].status/applied_at/channel` 来自 application（`:30,31,34`）；`interviews` 统计 status∈(interview,offer)（`:38`）；`offers` 统计 status=="offer"（`:39`）。
   - S2 offer→revive applied 后漏斗 `interview_rate=1.0, offer_rate=1.0`；若 status 对齐为 applied，这两个率会变为 `0.0`（`counts.applications` 仍 1，行 applied_at 按 Q3 决定是否保留 2026-11-01）；S1 withdrawn→revive applied 后行 status 从 withdrawn 变 applied（rates 仍 0）。
3. **Dashboard / 复盘 / 看板统计**
   - `dashboard.py:106-124` `_job_funnel_stage` 只读 `library_jobs.status_canonical/applied_at/offer_at`；revive 保留 `offer_at`/`applied_at`（ADR-0027），故 S2/S11 修复前后 dashboard KPI 始终 `{applied:1, interview:1, offer:1}`。
   - `review.py:131-134` stage_distribution 读 job status（S11 after `{'applied':1}`）。
   - `static/app/format.js:2258-2269` `jobFunnelStage`、`job-hall-model.js:154-161` `peakStage` 同样按 job 时间戳历史峰值。
   - **双口径提示**：修复 application.status 后，漏斗按事实源「当前状态」会显示 applied，而 dashboard/看板统计按 ADR-0027「历史峰值」（保留的 offer_at）仍计 offer/interview；这是既有口径差异被漂移掩盖后的显露，本票不统一 dashboard 口径（不在任务范围；如 owner 希望统一，另开票）。
4. **前端展示**
   - `format.js:4715-4733` `applicationSummaryHtml` 展示 application.status badge 与 applied_at/channel/outcome_at；`funnelHtml`（`:4784+`，表格行在 `:4823` 附近）展示 `applied_at`、`channel`、`JobStatusLabel(row.status)`。修复后无需前端改动，展示自动对齐（applied_at/channel/status）。
5. **快照**：`_persist_job_update:2156-2158` 因 target applied（含 revive）写 legacy snapshot（S1/S2 snapshots 0→1）；与 `application_snapshots` 读取端点/前端抽屉相关，属 B20-C（Q4），本票不改变也不新增快照策略。

### 2.7 阻塞项与降级（诚实边界）

**阻塞项（需 owner 答复后才能冻结 v2/实现）**

1. **Q1 修复落点**：store application-sync 方法按状态对齐（推荐）vs router 显式 revive 同步 vs 仅投影层；以及是只改 revive 请求路径还是按「job 处于活跃投递阶段」的所有调用（推荐，store 不可见 revive 布尔，且非 revive append-only 不改 job status 自然排除）。
2. **Q2 对齐范围**：仅 revive→applied（推荐；revive→interview 现状已对齐加回归锁）vs applied+interview 统一 helper vs 连非 revive delivered append-only 也对齐/改 422（可能推翻 A/D 对照，须显式重新裁决）。
3. **Q3 `applied_at` 语义**：未显式传日期时保留 application 原日期（推荐；显式日期仍覆盖）vs 仅对齐分支保留 vs 保持今天改写。需 owner 知悉 Q3=A 也会影响 S6/S7 非 revive append-only 与 S10 无日期 `POST /application` 重记（A 票 AC4 已将 delivered applied_at 漂移归 B20-B，但不含 POST 重记语义）。
4. **Q4 snapshot 边界**：推荐不碰（B20-C 统一裁决）；若本票顺手抑制 revive snapshot 需与 C 票/ADR 同步。
5. **Q5 附带字段**：revive 路径清空 `channel`（S1/S2/S5–S7/S9 实测）与 `outcome_at` 处置是否同票修（推荐保留 channel 原值、outcome_at 维持 #224 历史值）。
6. **Q6 存量漂移行**：默认不回填/不迁移（推荐）；如需回填另开只读盘点/运维票。

**降级/残余风险（不在本票修，如实标注）**

- **B20-C（项 3）**：`application_snapshots` 在 revive/append-only 下仍写入（S1/S2/S6/S7）；本票不改写/删快照。
- **B20-D 残余**：D 票 Q5 的 bulk FSM 旁路（`withdrawn→draft`、`offer→interview/draft`）与 bulk delivered 现状不在本票；本票只保证不改其行为。
- **store `update_job` 不同步 application**：S8 证明 store 直调 revive 后 app 仍旧态；这是现行架构（router 负责 sync），本票默认不改；若 owner 要求 store 原语也同步，需扩展 Allowed paths/测试面并重新评估。
- **dashboard vs funnel 双口径**：修复后漏斗 offer_rate 下降而 dashboard 历史峰值不变（§2.6.3），保留为已知差异，不顺手统一。
- **历史漂移数据**：存量 `job_applications.status='withdrawn'/'offer'` 但 `library_jobs.status='applied'` 的旧行不自动修复（Q6=A）。
- **前端**：无 UI 改动；不存在「revive」专属按钮，修复作用于既有 API 行为（#226/B20-A 同路径）。
- **测试环境**：本轮复现脚本为只读临时库；未验证真实实例数据中的漂移行数量（需 owner 授权另做只读盘点）。

---

## 3. 修复面候选（窄）与推荐

### 候选 1（推荐）：store application 同步层按「阶段状态」对齐（`upsert_job_application` existing 分支为主，`_sync_application_for_status` 共用 helper）

位置：`src/resualign/job_library/__init__.py`（唯一生产文件），不动 router/schema/FSM/bulk/快照。

推荐逻辑（按 §10 推荐口径 Q1=A、Q2=A、Q3=A、Q4=A、Q5=A 书写）：

1. **在 `upsert_job_application` existing 分支（`:2810-2835`）做状态对齐**：
   - 读 `current_status = canonical_status(job["status"])`（update_job 已提交后的岗位投影）与 `existing_status = canonical_status(existing["status"])`。
   - 对齐条件：`current_status ∈ {"applied","interview","offer"}` 且 `existing_status ∈ {"offer","withdrawn","rejected"}` 且 `existing_status != current_status`（覆盖 revive withdrawn/offer→applied 以及既有 #224 rejected 对齐；不触碰非 revive append-only，因为那时 job 仍是 withdrawn/offer/终态，`current_status` 不在活跃集或已相同；不把 interview/offer 降级）。
   - 命中才把 `job_applications.status` 更新为 `current_status`；`outcome_at` 沿用 #224 保留历史值（Q5=A）。
   - 未命中保持现状（如 job 仍 withdrawn 的 S6：existing withdrawn 不变；job 仍 offer 的 S7：existing offer == current 不变）。
   - 注意：不按 `revive` 请求标志分支，而是按 DB 中「job 已到活跃阶段而 app 仍是终态」判定；router 的 `revive` 语义已体现在 update_job 的投影结果里；非 revive append-only 不更新 job status，因此天然不触发。**这是「全部调用按状态对齐」，行为上等价于 revive 的终态→活跃对齐。**
2. **`_sync_application_for_status` existing 分支（`:2699-2725`）共用同一内部纯 helper**：
   - 当 `target == "applied"` 且 `job["status"]` 活跃、existing 为终态时对齐（修复直接调用 `sync_job_application_status(..., "applied")` 的 store 直调一致性）；现有 `target ∈ ("interview","offer")` 写 status（`:2715-2719`）与 `withdrawn/rejected` 分支（`:2650-2665`）不变。
   - 保持 bulk 调用传更新前 `row` 的语义：delivered bulk `withdrawn→applied`（row.status=withdrawn，不活跃）不触发对齐、`offer→applied`（row.status=offer，existing=offer 已相同）不触发 → D 票 delivered 对照不变；实现后必须重跑 `tests/api/test_kanban_transitions.py` 核验。
   - 抽取内部纯函数（如 `_aligned_application_status(existing_status, job_status)`，无 IO、无公共 API/OpenAPI 影响），两处共用，避免规则漂移。
3. **`applied_at`（Q3=A）**：`applied = (applied_at or "").strip() or (existing["applied_at"] or "").strip() or self._today_string()` 仅对 existing 分支生效（新行无 existing 仍用参数/今天）；显式传入 applied_at 仍优先覆盖（S9 语义保持）。
4. **`channel`（Q5=A）**：existing 分支中若入参 `channel.strip()` 为空则保留 `existing["channel"]`，非空仍覆盖（`test_record_application_binds_version...` 的 channel=平台 仍通过）；`notes` 已用 `notes or existing.notes` 保持；`outcome_at` 不写（保留）。
5. **不改**：`_resolve_job_update_lifecycle`（A/D/#226 守卫与文案零改动）、`update_job`、`_persist_job_update`、`bulk_update_status`、`status_lifecycle.py`、router（`jobs.py:859-863` 可保持现值传参）、schema/OpenAPI、前端。
6. **与 A/D 票守卫及 #226 文案的关系**：
   - #226/B20-A 守卫只在「无 application」时 422；本票只处理「有 application」的既有行对齐，互不干扰，错误文案不变；A 票 AC4 已把 delivered status/applied_at 漂移归 B20-B。
   - B20-D 守卫只在 never-delivered closed terminal 拦截；bulk delivered 对照走 `_sync_application_for_status`（传更新前 row），按第 2 点保持零行为变化，D 票测试零 diff。
   - #224 既有测试 `test_revive_rejected_job_to_applied_aligns_application` 继续通过，且对齐口径从 rejected 扩展到 offer/withdrawn。

- 优点：单一事实源对齐入口；HTTP 与 store sync 调用都覆盖；同事务单条 UPDATE，无新查询/无新字段；不改 router/schema/FSM/bulk/快照；diff 集中在 `__init__.py` 少量行；保留 A/D/#226 既有语义。
- 缺点：`upsert_job_application` 本身在 store 层无法区分「revive」与「POST 无日期重记」，故全局保留 applied_at/channel 会影响非 revive 路径（S6/S7/S10），需 owner 在 Q2/Q3/Q5 明确；store 直调 `update_job(revive=True)` 本身仍不同步 application（现行架构）。

### 候选 2：router 显式同步 revive 路径 + store 仅按显式标志对齐

- 在 `src/resualign/api/routers/jobs.py:824-874` 的 `update_library_job` 中识别 `req.revive` + target applied，显式传 `align_status=True`/`revive=True` 或 `applied_at=job.get("applied_at")` 给 `upsert_job_application`/新方法；store 只在标志为真时对齐。若采用需把 `src/resualign/api/routers/jobs.py` 加入 Allowed paths；请求体已有 `revive`，不改 schema/OpenAPI（若新增响应字段才需 schema+contracts 快照预列）。
- 优点：改动行为面最窄，只影响显式 revive 请求；store API 保持原语义。
- 缺点：规则分散（router 判断 revive、store 执行对齐），两个文件、两份条件易漂移；store 直调 `sync_job_application_status`/`upsert_job_application` 仍可因其他调用者漂移；#224 靠 job 当前状态的对齐逻辑仍要留，形成双规则；不如候选 1 一致。

### 候选 3：只改投影/读取层（不动 `job_applications` 事实源）

- 不改写入；改 `GET /application` 组装、`application_funnel` 行与 rates、`job_timeline`、前端展示，全部从 `library_jobs.status/applied_at` 推导/覆盖 application 字段。
- 优点：不写事实源，避免迁移/旧数据更新。
- 缺点：直接违反 ADR-0067 决策 1/2（`job_applications` 为唯一事实源、`library_jobs` 为投影），DB 行长期与投影漂移；需改多个 reader + 可能改变 API 响应契约（`GET application` 返回不再是存储行，需核对 schema/前端/测试），文件面更大；不推荐。

### 推荐结论

采用**候选 1**，按 §10 推荐口径 `Q1=A、Q2=A、Q3=A、Q4=A、Q5=A、Q6=A`。若 owner 选择 Q1=B 需把 `src/resualign/api/routers/jobs.py` 加入 Allowed paths 并更新 §5/§6/§8；若选 Q2=C 或 Q3=C 需先改写对照 AC 并显式记录对 A/D 票既往口径的重新裁决；若任何方案引入 schema/响应字段变化必须按 §4 条件预列 `contracts/openapi-*` 等门禁文件后再冻结。

---

## 4. Allowed paths（窄；按推荐方案 v1 预列，冻结后生效）

- `src/resualign/job_library/__init__.py`（唯一生产代码文件：`upsert_job_application` existing 分支对齐/日期/channel；`_sync_application_for_status` existing 分支共用内部纯 helper；不得改 `_resolve_job_update_lifecycle`、`_persist_job_update`、`bulk_update_status`）
- `tests/api/test_job_applications_api.py`（新增 API 级行为/回归/对照测试；不得修改/弱化既有断言，既有用例计数 34+N）
- `tests/storage/test_job_applications.py`（新增 store 级对齐/日期/回归测试；不得修改既有断言，22+N）
- `tests/api/test_application_funnel_api.py`（新增 revive 对齐后漏斗 row/rates 测试；不得修改既有断言，3+N）
- `plans/b20-ra-adj2-contract.md`（本草案 → owner 答复后冻结版 + 实施记录；dispatcher 安排）

**不在 Allowed paths（推荐方案下预期零 diff，出现需求即停止并回报）**

- `src/resualign/api/routers/jobs.py`、`src/resualign/api/schemas.py`（候选 1 不需要改 router/schema；Q1=B 才需预列 `routers/jobs.py`）
- `contracts/openapi-current.json`、`contracts/openapi-v1.json`、`contracts/incremental/manifest.json`、`tests/contracts/test_contract.py`（推荐方案无 schema/路由/字段变更；精确匹配门禁在 `tests/contracts/test_contract.py:178-185`，golden 增量在 `:134-176`，manifest 在 `:187-244`）
- `src/resualign/job_library/status_lifecycle.py`（纯 FSM 不变）
- `src/resualign/gate.py`、`tests/fixtures/gate/*`（ADR-0041 漂移锁无关）
- `src/resualign/static/**`、`tests/frontend/**`、`tests/extension/**`（无前端改动）
- `docs/**`（无需改 ADR/文档；若 Q4/Q5 引发 ADR 口径修订须 owner 另行授权；`plans/b20-ra-adjacent-audit.md` 为仓库外只读参考，禁止改动）
- `tests/api/test_pipeline_board.py`、`tests/api/test_timeline_followup.py`、`tests/api/test_local_ingest_snapshots.py`、`tests/api/test_kanban_transitions.py`、`tests/storage/test_status_lifecycle.py`（仅作为回归基线运行；本票不改其断言，若实现后发现必须改，停止回报而非擅自改）
- 其他未列文件/迁移/数据

> **条件预列（未冻结前不授权）**：
> - 若 owner 选 Q1=B（router 显式同步）：必须在 v2 把 `src/resualign/api/routers/jobs.py` 加入 Allowed paths 并重写 §3/§5/§6。
> - 若任何候选需要改请求/响应 schema 或新增字段/枚举（目前草案没有任何候选需要）：必须在 v2 预列 `src/resualign/api/schemas.py`、`contracts/openapi-current.json`、`contracts/openapi-v1.json`、`contracts/incremental/manifest.json`、`tests/contracts/test_contract.py`（以及任何精确匹配 fixture），否则精确快照门禁会迫使实现方绕断言。
> - Q2/Q3/Q5/Q6 的推荐候选不需要 router/schema/OpenAPI；若 owner 改选改变非 revive append-only 为 422（Q2=C 解释 ii）仍只在 `job_library/__init__.py`，但会触碰 B20-A 契约 §1.1/AC4 与既有对照测试，须 owner 显式重新裁决并更新 AC。
> - Q6 若选回填/迁移，须另行授权新路径（迁移/脚本/运维记录），不包含在本票 Allowed paths 内。

---

## 5. Acceptance criteria（可核查；按 §10 推荐口径 A/A/A/A/A/A 书写，owner 改选须先更新 v2）

1. **行为级红（基线 `9f599c72`）**：新增测试在未实现修复时失败，实现后通过；实现阶段必须记录「仅回退修复、保留新测试」的失败输出。至少包括：
   - API（`tests/api/test_job_applications_api.py`）：
     - `test_revive_delivered_withdrawn_to_applied_aligns_application_status_and_keeps_applied_at`：新建 job → 保存定稿 → `POST /application {"channel":"官网","applied_at":"2026-11-01"}` → `PATCH /application {"status":"withdrawn","outcome_at":"2026-11-20"}` → `PATCH /jobs/{id} {"status":"applied","revive":true}`。基线（S1）：200、app.status=withdrawn、applied_at=2026-12-16、channel=""；目标断言 app.status=**applied**、applied_at=**2026-11-01**、outcome_at=2026-11-20、channel=**官网**、应用仍 1 行（需在基线红）。
     - `test_revive_delivered_offer_to_applied_aligns_application_status_and_keeps_applied_at`：record(2026-11-01) → job offer(offer_at=2026-11-15) → revive applied。基线（S2）：app.status=offer、applied_at=2026-12-16；目标断言 app.status=**applied**、applied_at=**2026-11-01**、job.offer_at=2026-11-15 保留、channel 官网（红）。
     - `test_revive_rejected_to_applied_keeps_original_applied_at_and_channel`（#224 补强新用例，不改既有用例）：record(2026-11-01) → app rejected(outcome_at=2026-12-07) → job revive applied；断言 app.status=applied、applied_at=**2026-11-01**、outcome_at=2026-12-07、channel=官网（基线 status 已绿，但 applied_at 今天/channel "" → 红）。
     - `test_revive_applied_with_explicit_applied_at_updates_both_job_and_application`：record(2026-11-01) → withdrawn → revive applied + `applied_at="2026-10-01"`；断言 job.applied_at=2026-10-01、app.applied_at=2026-10-01、app.status=applied（基线 status 漂移 → 红；显式日期语义锁定）。
     - `test_revive_delivered_withdrawn_to_interview_keeps_application_aligned`：record(2026-11-01) → withdrawn → revive interview；断言 job interview、rejected_at 保留、app.status=interview、applied_at=2026-11-01、channel 官网（基线即绿，回归锁定）。
     - `test_patch_non_revive_delivered_withdrawn_to_applied_keeps_terminal_status_and_date`：record(2026-11-01) → app withdrawn → 非 revive PATCH job applied；断言 200、job 保持 withdrawn、app.status 保持 withdrawn（不新增反向漂移）；按 Q3=A 断言 app.applied_at=2026-11-01、channel 官网（基线 today/空 → 红；**若 owner 选 Q3=B 本用例日期/渠道断言改为基线 today/空，仅锁状态一致**）。
     - 可选：`test_revive_delivered_withdrawn_to_applied_timeline_has_no_stale_outcome`：revive 后 `GET /timeline` 不再含 `kind=="outcome"`（基线含「投递结果：withdrawn」→ 红）。
   - Funnel（`tests/api/test_application_funnel_api.py`）：
     - `test_funnel_after_revive_offer_to_applied_reflects_applied_status`：record(2026-11-01) → job offer → revive applied；基线（S2/S11）row.status=offer、offer_rate=1.0、interview_rate=1.0；目标断言 row.status=**applied**、applied_at=2026-11-01、channel 保留、rates interview_rate=0.0、offer_rate=0.0（红）。
   - Store（`tests/storage/test_job_applications.py`）：
     - `test_upsert_job_application_aligns_terminal_status_after_revive_at_store`（参数化 existing 终态 `withdrawn`/`offer`，可加 `rejected`）：建 job + save draft → `upsert_job_application(channel="官网", applied_at="2026-11-01")` → `update_job_application_outcome(..., "withdrawn"/"offer"/"rejected")` → `store.update_job(TENANT, jid, status=<target_active>, revive=True)` → `store.upsert_job_application(TENANT, jid)`；断言 app.status 对齐 job 当前活跃状态（通常 applied）、applied_at=2026-11-01、channel=官网、outcome_at 保留（基线 withdrawn/offer 绿? status 仍旧 → 红；rejected 的 status 已对齐但 applied_at/channel 红）。
     - `test_sync_job_application_status_applied_aligns_after_revive_at_store`：同上准备后 `store.update_job(..., status="applied", revive=True)` → `store.sync_job_application_status(TENANT, jid, "applied")`；断言 app.status=applied、applied_at 保留（基线 app 仍 withdrawn → 红）。
     - `test_upsert_job_application_preserves_applied_at_without_explicit_date`：首次记录 applied_at=2026-10-28/channel=官网 → 再次 `upsert_job_application(TENANT, jid, channel="平台")`；断言 applied_at=2026-10-28（基线 2026-12-16 → 红）、channel=平台、1 行（对应 S10/Q3=A）。
     - `test_upsert_job_application_does_not_align_when_job_stays_terminal`：delivered withdrawn → 非 revive `store.update_job(..., status="applied", revive=False)`（append-only，job 保持 withdrawn）→ `store.upsert_job_application(TENANT, jid)`；断言 job withdrawn、app.status 仍 withdrawn、1 行（基线即绿，锁定不制造反向漂移）。
   - 若 Q2/Q3/Q5 选择与推荐不同的组合（例如只对对齐分支保留日期、只修 status），必须同步调整上述新增测试的目标值并重写本节，不得在实现时悄悄改断言。
2. **对齐语义（Q1/Q2/Q3/Q5 推荐）**：
   - delivered `withdrawn`/`offer`/`rejected` revive→`applied`：HTTP **200**；job `status_canonical="applied"`、job `applied_at` 保留原值（如 2026-11-01）、`offer_at`/`rejected_at` 按 ADR-0027 保留；`GET /application` 返回同一 `application_id`、1 行、`status="applied"`、`applied_at` 保留原值、`outcome_at` 保留原结果日期、`channel` 保留原值；`list_job_applications` 仍 1 行；funnel `counts.applications` 不变（仍 1），行 `status="applied"`、`applied_at` 原值、`channel` 原值，rates 按 applied 重算。
   - 显式 `applied_at` 的 revive 请求：job 与 application 的 `applied_at` 均为请求值（显式优先）。
   - delivered revive→`interview`：job/app 均 `interview`，`applied_at`/outcome_at/channel 保留（回归不改）。
   - 非 revive delivered `withdrawn`/`offer` → `applied`（A 票对照）：**仍 200**；job 保持原终态 `withdrawn`/`offer`；application.status 保持原终态不与 job 相反；1 行不增删；funnel 计数不变。Q3=A/Q5=A 下 application.applied_at 保留原投递日期且 channel 保留（相对基线 S6/S7 的 today/空是行为变化，**已由 owner 在 Q3/Q5 确认；若 owner 选 B 则保持基线日期/渠道刷新，仅在契约中记录残余**）。
   - `POST /application`：显式 channel/applied_at 仍按现状更新；无日期重记按 Q3=A 保留原 applied_at（S10）。
   - 对齐不得产生新 application 行、不得删除行、不得改 `application_id`；不得把 never-delivered 路径变成 200（#226/B20-A 422 不变）。
3. **守卫/契约边界（推荐候选 1）**：
   - `src/resualign/job_library/__init__.py` 中 `_resolve_job_update_lifecycle`、`_closed_terminal_without_delivery_fact`、`_is_closed_terminal_delivery_transition`、`_persist_job_update`、`bulk_update_status` 零行为改动；`status_lifecycle.py`、`api/routers/jobs.py`、`api/schemas.py` 零 diff。
   - #226 两拒绝用例（`tests/api/test_job_applications_api.py:467-521`）与存储两用例（`tests/storage/test_job_applications.py:96-119`）、B20-A 全部用例（`test_job_applications_api.py:552-730`、`test_job_applications.py:160-275`）、B20-D 全部用例（`test_kanban_transitions.py:441-605`、`test_job_applications.py:279-340`）原样通过；#226 文案「从未投递的岗位不能重新打开为已投递/面试中；请使用记录投递或先重新打开为草稿」不变。
   - D 票 delivered 对照（bulk `withdrawn→applied` 岗位/app 均保持 withdrawn；`withdrawn→interview` 均 interview；`offer→applied` 均保持 offer；append-only 重记）保持原行为；`_sync_application_for_status` 用的共享 helper 不得把 bulk append-only 的 pre-update `row` 误判为活跃对齐。
   - Agent 不得以「跳过已投递岗位的同步」「删除既有对齐逻辑」等绕过；对 delivered 对齐必须只 UPDATE 既有行。
4. **快照（Q4=A）**：不修改 `should_snapshot` / `_insert_application_snapshot` / `_persist_job_update`；不新增/移除快照写入；`tests/api/test_local_ingest_snapshots.py` 原样通过；B20-B 新增测试**不对 revive 的 legacy 快照行数做策略性断言**（现状 S1/S2 的 1 条快照副作用留 B20-C 裁决，不固化也不修改）。
5. **范围与契约**：`git diff --name-only origin/main` 仅 §4 Allowed paths；`contracts/openapi-*.json`、`contracts/incremental/manifest.json`、`tests/contracts/test_contract.py`、`tests/fixtures/gate/*`、`src/resualign/gate.py`、`src/resualign/api/routers/jobs.py`、`src/resualign/api/schemas.py`、`src/resualign/job_library/status_lifecycle.py`、`src/resualign/static/**`、`tests/api/test_pipeline_board.py`、`tests/api/test_local_ingest_snapshots.py`、`tests/api/test_kanban_transitions.py` 零 diff；无 schema/迁移/新列/数据清理。
6. **门禁与证据**：
   - §6 全部命令通过；全量 pytest 通过数 **≥ 基线通过数 + 本票新增用例数**、skipped ≤ 基线（预期 7）；相关文件收集计数 ≥ §2.5 基线 + 新增；coverage ≥85%；ruff、modgraph、契约、前端/扩展回归、imports-check 通过。
   - 每条证据绑定实现 commit `HEAD SHA` + `git status --short`；行为级红须提供「仅回退实现（保留新测试）」的失败输出与恢复后通过读数；由独立 `verifier` 新会话（只读工具、优先不同模型）亲自重跑 §6 并核对 AC；Implementer 自评/贴日志不构成通过证据。

---

## 6. Verification commands（仓库根；PowerShell 把 `PYTHONPATH=src` 设为 `$env:PYTHONPATH = "src"`）

```bash
# 1) 全量后端回归（基线见 §2.5；实现后应 >= 基线+N passed，skipped=7）
PYTHONPATH=src python -m pytest tests/ -q

# 2) 本票相关文件子集（本轮基线：136 passed in 115.30s；含新增用例后通过数应增加）
PYTHONPATH=src python -m pytest \
  tests/api/test_job_applications_api.py \
  tests/api/test_pipeline_board.py \
  tests/storage/test_job_applications.py \
  tests/storage/test_status_lifecycle.py \
  tests/api/test_application_funnel_api.py \
  tests/api/test_timeline_followup.py \
  tests/api/test_kanban_transitions.py \
  tests/contracts/test_contract.py -q

# 2b) 相关行为文件用例计数（基线：job_applications_api 34 / pipeline_board 12 /
#     storage job_applications 22 / status_lifecycle 26 / application_funnel_api 3 /
#     timeline_followup 8 / kanban_transitions 23 / test_contract 8；实现后只增不减）
PYTHONPATH=src python -m pytest tests/api/test_job_applications_api.py tests/api/test_application_funnel_api.py tests/storage/test_job_applications.py --collect-only -q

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
  src/resualign/api/routers/jobs.py src/resualign/api/schemas.py \
  src/resualign/job_library/status_lifecycle.py src/resualign/static \
  tests/api/test_kanban_transitions.py tests/api/test_pipeline_board.py \
  tests/api/test_local_ingest_snapshots.py tests/contracts/test_contract.py
```

> 说明：§2.5 与 §6 的全部读数均为 2026-12-16 在基线 `9f599c72` 上本轮实测（全量 1566 passed / 7 skipped；子集 136 passed）；实现后证据必须现场重跑并记录新通过数/新增计数，不以本基线代替。

---

## 7. Forbidden（硬约束）

- 在 owner 答复 §10 Q1–Q6 并冻结 v2 之前实现、修改源码/测试/契约、提交、push 或开 PR（本轮只读勘察；唯一产物为本文件）。
- 修改 §4 以外的文件；特别是 `src/resualign/api/routers/jobs.py`、`api/schemas.py`、`status_lifecycle.py`、任何 `bulk_update_status` 行为、`_resolve_job_update_lifecycle` / `_persist_job_update` 行为、OpenAPI 快照、gate fixture、前端、docs/ADR（除非 owner 在 v2 明确扩大授权并预列 Allowed paths）。
- 删除/弱化/改写任何既有断言或测试（尤其 #226/B20-A `tests/api/test_job_applications_api.py:467-779` 与 `tests/storage/test_job_applications.py:96-275`、B20-D `tests/api/test_kanban_transitions.py:441-605`、append-only `tests/api/test_pipeline_board.py:296-313`、revive 对照 `:337-407`、timeline `tests/api/test_timeline_followup.py:87-127`、快照 `tests/api/test_local_ingest_snapshots.py:295-407`）；跳测试、关 lint/typecheck、伪造日志/读数；Implementer 自宣通过。
- 改变 PATCH 单条未投递守卫（#226 422 文案 / B20-A 422 文案与无副作用）、D 票 bulk 守卫与 delivered 对照、纯 FSM 矩阵；把本票扩大成 B20-C 快照策略/B20-D Q5 FSM 旁路/BYOK/指标口径改造。
- 在 `upsert_job_application` 对齐时新建/删除 application 行、改 `application_id`、改 `outcome_at` 策略未经 Q5 确认；把非 revive append-only 的 job status 改成 applied 或让 application 状态与 job 相反（制造反向漂移）。
- 把 `applied_at` 改为今天/清空 channel 的旧行为继续留在 revive→applied 主路径（推荐口径下）；把显式请求 `applied_at` 忽略；对 never-delivered 路径返回 200/404 代替既有 422。
- 新增 schema/迁移/列；迁移、批量改写、删除或回填历史 `job_applications`/`library_jobs`/`application_snapshots` 数据（Q6 默认否）。
- 改动 `update_job` 让它隐式同步 application、或把同步移出 router 导致 store/API 行为分叉（未经 Q1 裁决）。
- 读取/写入真实数据/日志目录、使用真实密钥、把密钥写入证据或报告；改动其他工作区（`b20-ra-audit` 等）或仓库外 `plans/b20-ra-adjacent-audit.md`。

---

## 8. 影响评估（既有测试 / ADR / 相邻票 / 前端 / 数据）

- **既有测试**：按 §2.4 全量核对，无既有测试断言 revive 后 application.status 维持旧终态或 applied_at/channel 被改写；既有用例预计零修改通过。若实现阶段发现任何既有测试需要修改，视为范围/口径信号，停止并回报（尤其 `test_record_application_binds_version_and_projects_state` 第二次 upsert 的 date 未断言、`test_revive_delivered_withdrawn_keeps_existing_application` 只断言存在/数量）。
- **ADR 口径**：
  - ADR-0067 决策 1/2：`job_applications` 为唯一投递事实源，`library_jobs.applied_at/status` 为投影。现状 PATCH 先改 job 再同步 application；本票按 #224 先例让事实源对齐显式 revive 后的活跃阶段，使二者一致，不改写入顺序，无需修订 ADR。
  - ADR-0027：revive 保留终态时间戳（job `offer_at/rejected_at` 与 job `applied_at` 保留）与「历史峰值」统计口径不变；本票不改 job 侧时间戳语义。
  - 若 owner 选择在 Q5 变更 outcome_at 口径（如清空/置今天）或 Q2/Q3 改变非 revive 对照，需同步确认是否修订 ADR/文档，不能在本票悄改。
- **既有对照与相邻票**：
  - B20-A：AC4 明确把 delivered status/applied_at 漂移归 B20-B；本票不改 A 票守卫、文案、422、never-delivered 行为；Q3=A/Q5=A 对非 revive delivered append-only（S6/S7）的 applied_at/channel 是「漂移修复的延伸」，需 owner 在 Q3/Q5 显式确认（不推翻 200/岗位保持终态/唯一行/funnel 计数）。
  - B20-D：本票不改 `bulk_update_status`；D 票 delivered 对照（S5–S8）零行为变化；共享 helper 需保证 bulk 传 pre-update `row` 不会被误对齐；`tests/api/test_kanban_transitions.py` 零 diff 通过。
  - #226：`_resolve_job_update_lifecycle` 与 422 文案零 diff；既有 #226 测试原样通过。
  - B20-C（项 3）：revive 路径 legacy 快照写入仍在（S1/S2）；本票只保证不触碰快照策略（Q4=A），C 票若窄修需同时覆盖 PATCH `update_job`（`_persist_job_update:2156-2158`）与 bulk 两处 snapshot 调用点（`bulk_update_status:3245,3306`）。
- **前端/UX**：后端修复后 `applicationSummaryHtml`（format.js:4715-4733）、`funnelHtml`（:4784+）自动显示对齐后的 status/applied_at/channel；无前端代码改动。已知观感变化：offer→revive applied 后漏斗 offer_rate 从 1.0→0.0、interview_rate 从 1.0→0.0，而 dashboard KPI 历史峰值仍计 offer（因 offer_at 保留），属既有双口径差异（§2.6.3），建议 owner 知悉或另开口径统一票。
- **数据/性能**：`upsert_job_application` 已是单连接单事务；对齐只是 existing 分支内条件 UPDATE 的字段集合变化，无新查询、无迁移、无索引变更；单用户 SQLite 性能可忽略。
- **存量数据**：默认不回填（Q6=A）；历史已漂移行（status=withdrawn/offer 而 job=applied）保持现状，后续如需盘点/回填另开只读盘点与运维票。
- **接口契约**：推荐方案不改请求/响应 schema、路由、OpenAPI；`GET /application`、funnel、timeline 返回值字段名不变，仅字段值从漂移值变为对齐值；`contracts/openapi-*.json` 零 diff。

---

## 9. 实施顺序（owner 答复 §10 并冻结 v2 后）

1. **Owner 裁决**：答复 §10 Q1–Q6（推荐 A/A/A/A/A/A）；协调方更新本文件为 v2 冻结并确认 Allowed paths（如需 router/schema/contracts 变更一并预列）。
2. **Implementer 隔离**：独立 worktree/分支从 `origin/main` 重新 `git fetch`，记录基线 SHA 与 `git status --short`；不共享脏工作区。
3. **先写行为测试**：按 §5 AC1 在 `tests/api/test_job_applications_api.py`、`tests/api/test_application_funnel_api.py`、`tests/storage/test_job_applications.py` 追加新用例；在基线 `9f599c72` 上运行记录红（预期 S1/S2/S5 的 status/date/channel、同步 applied、funnel rates 等断言失败；对照/回归用例基线即绿；store 对齐用例 withdrawn/offer 红）；不得改既有测试。
4. **实现最小修复**：按 Q1=A 在 `src/resualign/job_library/__init__.py` 的 `upsert_job_application` existing 分支与 `_sync_application_for_status` existing 分支共用的内部纯 helper 实现对齐 + Q3/Q5 口径；确保不改 `_resolve_job_update_lifecycle` / `_persist_job_update` / `bulk_update_status` / router / schema / FSM / 前端 / docs。
5. **局部验证**：重跑 §6 第 2/2b 条子集；确认 `git diff --name-only origin/main` 仅 §4 Allowed paths；确认敏感路径与 OpenAPI/gate/bulk/pipeline_board 零 diff。
6. **全量门禁 + 证据**：按 §6 跑全量 pytest、覆盖率、ruff、modgraph、前端/扩展回归；记录 HEAD SHA、`git status --short`、行为级红输出（仅回退实现保留新测试）、通过数/skipped/新计数/coverage；把实施记录追加到本文件 §12。
7. **独立 Verifier + 人审**：全新 `verifier` 会话（只读工具、优先不同模型）亲自重跑 §6 全部命令并核对 AC；人审四问留痕；owner 书面签收后合并/关闭票。若实现中发现 Q2/Q3/Q5 新语义问题，回到 owner 更新 v2，不得自行扩大范围。

---

## 10. Owner 决策问题（每题 ≥2 候选 + 推荐；未答复前不得代答）

### Q1 修复落点：store application 同步层按状态对齐（推荐）vs router 显式同步 vs 只改投影层？只改 revive 路径还是全部？

- **候选 A（推荐）— store application 同步方法按「job 活跃阶段 vs application 终态」对齐，不按请求 `revive` 标志分支**：在 `src/resualign/job_library/__init__.py` 的 `upsert_job_application` existing 分支（`:2810-2835`）和 `_sync_application_for_status` existing 分支（`:2699-2725`）共用内部纯 helper：当 `canonical_status(job["status"]) ∈ {"applied","interview","offer"}` 且 `canonical_status(existing["status"]) ∈ {"offer","withdrawn","rejected"}` 且两者不同 → 把 application.status 写成 job 当前活跃状态。`upsert_job_application` 是 router applied 目标的实际落点（`jobs.py:859-863`）；router→interview 的 `_sync_application_for_status` 现状已对齐，helper 只让 store 直接以 applied 同步时也一致。**不是只改 revive 请求路径**：`revive` 语义已体现在 `update_job` 提交后的 job 投影（applied），非 revive append-only（A 票对照）不改 job status（仍 withdrawn/offer）因此条件天然不触发、行为不变；store `update_job` 本身仍不同步 application（现行架构，S8）。理由：单一事实源写入口、同事务、覆盖 HTTP 与 store sync 调用、保留 #226/B20-A/B20-D 守卫与全部文案、不改 router/schema/OpenAPI/FSM/bulk/前端、diff 最小。代价：不能区分 revive 与无日期重记，因此 Q3/Q5 的 applied_at/channel 保留会影响非 revive 路径（已在 Q3/Q5 显式提出）。
- **候选 B — router 显式同步 + store 按显式标志对齐**：`jobs.py:824-874` 在 `req.revive and target_status=="applied"` 时给 `upsert_job_application` 传新标志（或走扩展后的 sync），store 仅标志为真时对齐；需把 `src/resualign/api/routers/jobs.py` 加入 Allowed paths（不改 schema/OpenAPI，`revive` 已在 `JobUpdateRequest:103-106`）。理由：行为面最窄；代价：规则分散两份（router 判 revive + store 执行；#224 仍需按状态逻辑）、store 直调/其他调用者仍漂移、两文件联动与测试面变大、与 #226/B20-A「store 生命周期层统一」先例不一致。
- **候选 C — 只改投影/读取层（不动事实源行）**：`GET /application`、`application_funnel`、`job_timeline`、前端展示改从 `library_jobs.status/applied_at` 推导；不改写 `job_applications`。理由：不碰写入；代价：违反 ADR-0067 决策 1/2（事实源必须准确），DB 永久漂移、多个 reader/API 响应契约（GET application 字段值来源）变化、可能触碰 schema/contracts 精确门禁、范围更大，不推荐。
- **推荐：候选 A**。若选 B，冻结前请将 `src/resualign/api/routers/jobs.py` 预列 Allowed paths 并重写 §3/§4/§5/§6/§8；若选 C 需重写范围与 ADR 影响说明（并预列任何 schema/contracts）。

### Q2 对齐范围：仅 revive→applied（推荐）vs revive→applied+interview vs 连非 revive delivered append-only 也对齐？

- **候选 A（推荐）— 仅 revive→applied 的 status 对齐（覆盖 withdrawn/offer/rejected 三个终态来源；revive→interview 现状已对齐并加回归断言锁住）**：revive→applied 是唯一漂移目标（S1/S2/S5；revive→interview 在 S3/S4 已 status=interview）；非 revive delivered append-only（S6/S7）job 保持原终态，application 保持原终态（不制造反向漂移），200/唯一行/funnel 计数对照不变。理由：精确修复缺陷面；不动 A/D 票既定对照；保持 projection/fact source 同向一致。说明：若 Q3=A/Q5=A，非 revive append-only 的 `applied_at`/`channel` 会从 today/空改为保留原值（A 票 AC4 已将 delivered applied_at 漂移留给 B20-B，属对齐延伸，需在本 Q 知悉；若 owner 要求非 revive 逐字段不变，选 Q3=B/Q5=B）。
- **候选 B — revive→applied + revive→interview 统一走同一对齐 helper/测试面**：把两个 revive 目标统一由同一纯 helper 处理并补两套强断言。理由：规则对称、防未来漂移；现状行为不变（interview 已是目标状态），只增加重构 diff 与测试；风险较低但收益有限，可能让实现方触碰更多 `_sync_application_for_status` 分支。
- **候选 C — 连非 revive delivered append-only 也对齐 / 改语义**：
  - 解释 (i)：保持 job 仍 withdrawn/offer，却把 application.status 对齐为 applied → **制造反向漂移**（事实源 applied vs 投影 withdrawn），不可取；
  - 解释 (ii)：把非 revive delivered withdrawn/offer→applied 从 200 append-only 改为 422/必须 revive（或直接把 job 改为 applied）→ **推翻 B20-A 契约 §1.1/AC4 与 B20-D 的 delivered 对照口径**（A 票当时即要求 delivered 200 不变），**需 owner 重新裁决既往口径**并同步重写 A/D 契约、测试与可能文档；不推荐在本票顺手做。
- **推荐：候选 A**。若 owner 选 B 或 C，须在 v2 明确更新 §1.1/§5/§8 与受影响契约/测试清单。

### Q3 `applied_at` 语义：revive 后保留原 application 投递日期（推荐）还是改写为今天？

- 事实依据：基线 S1/S2 中 job 保留 `applied_at=2026-11-01`（`status_lifecycle_fields:167-171`），application 却被 `upsert_job_application:2777-2778,2832` 写成今天；S5（#224）同样把 2026-11-01 改今天；S9 显式传 `applied_at=2026-10-01` 时 job 与 app 都写 2026-10-01（显式日期当前优先）；S6/S7 非 revive append-only 也把 app 日期改今天；S10 `POST /application` 无日期重记把 2026-10-28 改今天。既有测试：`tests/storage/test_job_applications.py:52-55` 第二次无日期 upsert 只断言 id/channel/行数、不断言日期；`tests/api/test_job_applications_api.py:137-147` 只锁显式日期；`test_patch_applied_at_only_delivered_withdrawn_stays_allowed:757-779` 只锁 job.applied_at。消费者：funnel 行 `applied_at`（`application_funnel.py:30`）与排序（`list_job_applications:2589`）、timeline detail（`__init__.py:2964`）、前端摘要/漏斗表；dashboard KPI 用 `library_jobs.applied_at`（`dashboard.py:120-121`），不受 application date 影响。
- **候选 A（推荐）— `upsert_job_application` existing 分支未显式传 `applied_at` 时保留 `existing.applied_at`（为空才 today）；显式传参仍覆盖**：即 `effective = explicit or existing.applied_at or today`。覆盖 revive（S1/S2/S5）、#224、append-only（S6/S7）、无日期 POST 重记（S10）；显式日期（S9/记录投递表单）照旧。理由：投递日期是 P0 证据链核心字段（ADR-0067 决策 1），非投递动作不得抹掉原日期；与 job 侧保留一致；实现单点 1 行；既有测试无日期断言冲突。**影响披露**：S6/S7（A 票非 revive 对照）与 S10（POST 重记）的 `applied_at` 也会从 today 改为保留原值；A 票 AC4 已把 delivered applied_at 漂移归 B20-B，但 POST 重记语义未被前票提及，请 owner 确认接受。
- **候选 B — 仅在状态对齐命中分支保留 `existing.applied_at`，其他 upsert 维持 today**：revive→applied 保留原日期（S1/S2/S5），S6/S7 非 revive append-only 与 S10 POST 重记保持基线 today；改动影响面更小，但同一函数存在两条日期规则、非 revive append-only 日期漂移留残余（与 job `2026-11-01` 仍不一致），实现更绕。
- **候选 C — 保持现状（revive 后也写 today），本票只修 status**：不推荐；job `applied_at=2026-11-01` 与 fact source `today` 矛盾继续存在（正是审计项 2 后半问题），证据链日期失真。
- **推荐：候选 A**（若 owner 担心 POST 无日期重记语义，可改选 B；选 C 须在契约中明确不修 applied_at）。

### Q4 与 B20-C（legacy snapshot）边界：本票是否触碰快照？

- **候选 A（推荐）— 不触碰快照策略**：只保证 B20-B 的 status/date/channel 对齐不新增/删除快照；不修改 `_persist_job_update:2156-2158`、`_insert_application_snapshot`、`bulk_update_status:3245,3306`；revive 路径现状（有定稿时写 1 条 legacy snapshot，S1/S2 0→1）保持，由 B20-C 统一裁决 ADR-0067 决策 4 / ADR-0028 口径。理由：快照策略涉及 ADR 冲突与前端抽屉，D 票已按 Q4=A 同样收口；避免 PATCH/bulk 快照分叉与重复裁决；B20-B 新增测试不作 revive 快照行数策略断言，仅 `test_local_ingest_snapshots.py` 回归。
- **候选 B — 本票顺手抑制 revive 路径 snapshot**：在 `_persist_job_update` 需要把 revive/来源终态传入并抑制 `should_snapshot`，bulk 两处同步改；理由：消除 revive 写快照副作用；代价：侵入 B20-C/ADR 裁决、需改 `_persist_job_update`/bulk（超出推荐窄面）并与 C 票重复；若与 C 合并需 owner 明确授权。
- **候选 C — 全局冻结/停写 `application_snapshots`**：最贴 ADR-0067 决策 4 字面；代价：破坏 ADR-0028 现役功能与多个既有快照测试/前端抽屉，属 B20-C 的 ADR 裁决，不推荐在本票做。
- **推荐：候选 A**。

### Q5 附带字段：revive→applied 路径清空 `channel`（本票新观测）与 `outcome_at` 如何处置？

- 事实依据：S1/S2/S5/S6/S7/S9 中 `upsert_job_application` existing 分支 `:2825-2835` 无条件写 `channel = channel.strip()`，router `jobs.py:861-863` 未传 channel → `""`，把 `channel=官网` 清空；`notes` 已用 `notes or existing.notes` 保留；`outcome_at` 不在 upsert UPDATE 字段内，保持原值（S5 outcome_at=2026-12-07）。显式传 channel 的路径（POST /application 表单/`test_record_application_binds...:52-54`）仍应覆盖。前端表单/漏斗/摘要展示 channel，空渠道会丢失证据链字段。
- **候选 A（推荐）— existing 分支：未显式传 channel（空串）时保留 `existing.channel`；`outcome_at` 维持 #224 历史保留口径（不写/不清）**：`channel.strip() or existing.channel`；显式 channel 仍覆盖。影响 revive 及 S6/S7 非 revive append-only、无 channel 的 legacy PATCH applied；无既有测试断言 channel 被清零（grep 验证），显式 channel 测试继续通过。理由：同属 existing 分支单点修复、保护证据链字段；`outcome_at` 保留与 #224 一致避免历史结果日期丢失（timeline/摘要按 status 展示，不影响当前阶段语义）。
- **候选 B — 仅对齐命中路径保留 channel/outcome_at，其他 upsert 维持基线清空**：影响面最小、不改 S6/S7 非 revive 观测；代价：同一函数两套规则、非 revive 路径仍清空 channel（证据丢失留残余）。
- **候选 C — 本票只修 status（+Q3 date），不改 channel/outcome_at，记录残余另票**：diff 最小；代价：revive→applied 实际仍会清空原渠道，B20-B 修复后同一请求仍损坏投递证据；若 owner 认为渠道属另一缺陷可选 C 并开相邻票。
- 关于 `outcome_at` 的替代口径：若 owner 希望 revive→applied 时清空 `outcome_at`（因为当前状态不再是终态），属改变 #224 既有行为（现有 rejected revive 测试未断言 outcome_at），需在 v2 明确写清并补测试；本契约推荐保留历史值（ADR-0027「曾经到过」语义）。
- **推荐：候选 A**（若求最窄可选 B/C；选 C 则 §5 日期/渠道/outcome 断言相应调整）。

### Q6 存量已漂移 `job_applications` 行是否回填/清理？

- **候选 A（推荐）— 不回填、不迁移**：本票只阻止未来写入；存量历史行（`library_jobs.status='applied'` 但 `job_applications.status` 仍 withdrawn/offer 等）保持原样；不写迁移、不改 schema、不清库；如需盘点，另开只读盘点票统计数量后再决定是否回填。
- **候选 B — 另开只读盘点票 + 可选一次性回填运维脚本**：先只读统计漂移行数量/分布，再由 owner 决定是否运行幂等回填脚本（需单独授权、备份、验证，不进本票 Allowed paths）。
- **候选 C — 本票内做迁移/自动回填**：用 MIGRATIONS 或启动自愈批量修正历史行；理由：一次清干净；代价：触碰 schema/迁移、可能误改真实历史状态、无法回滚/审计，且与任务默认「不做存量数据清理/迁移」冲突；不推荐。
- **推荐：候选 A**（若 owner 选 B，须在 v2 预列新路径与操作边界，本票不实现）。

---

## 11. 修订记录

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v1 草案 | 2026-12-16 | B20-B 只读勘察 worker 初稿（基线 `9f599c72ad7ae35a80c2a228dd6cc107aadd02dd`，含 B20-A `1d1b082` / B20-D `9f599c72`）：复现实测 S1–S11（含 channel 清空新观测与消费者影响）、file:line 现状、既有测试锁定行为、子集/收集计数基线、候选修复面、Allowed paths、AC、Verification commands、Forbidden、影响评估、owner Q1–Q6。**未冻结、未实现、未提交、未 push。** |
| v1.0 冻结 | 2026-12-16 | owner 裁决 Q1–Q6 全取推荐（A/A/A/A/A/A，item 219 事件 e3603）：store 同步层按状态对齐 / 仅 revive→applied / 未显式传则保留原 applied_at（含 S6/S7/S10）/ 不碰快照 / 保留原 channel + outcome / 不回填；状态行改已冻结；实现方开工，先单独提交冻结契约再实现 | owner 书面答复 item 219 |

---

## 12. 实施记录（2026-12-16，Implementer）

- 基线：`origin/main` = `9f599c72ad7ae35a80c2a228dd6cc107aadd02dd`（`git fetch origin` 后无新提交；含 B20-A `1d1b082` / B20-D `9f599c72`）。
- Owner 裁决：Q1=A、Q2=A、Q3=A、Q4=A、Q5=A、Q6=A（§10 全取推荐；item 219 事件 e3603）。
- 提交链（分支 `shing26/b20-b-adj2`）：
  - `9475443` `docs(b20-b): 冻结项2修复契约 v1.0（Q1–Q6 owner 裁决全取推荐）`（冻结契约，仅新增 `plans/b20-ra-adj2-contract.md`）
  - `a831900` `fix(jobs): delivered revive→applied 对齐 application 事实源（B20-B 项2）`（实现 + 测试；下文验证读数对应此提交内容，采集/重跑时基础树与该提交一致，`git status --short` 在 `a831900` 后为空）
  - 随后一次提交 `docs(b20-b): 记录项2实施与验证证据` 仅追加本节（最终 PR HEAD 以 `git log` 为准）
- 范围：`git diff --name-only origin/main` 仅 5 个 Allowed paths：`plans/b20-ra-adj2-contract.md`、`src/resualign/job_library/__init__.py`、`tests/api/test_job_applications_api.py`、`tests/api/test_application_funnel_api.py`、`tests/storage/test_job_applications.py`；敏感路径（`contracts/*`、`tests/fixtures/gate/*`、`src/resualign/gate.py`、`src/resualign/api/routers/jobs.py`、`src/resualign/api/schemas.py`、`src/resualign/job_library/status_lifecycle.py`、`src/resualign/static`、`docs`、`tests/api/test_kanban_transitions.py`、`tests/api/test_pipeline_board.py`、`tests/api/test_local_ingest_snapshots.py`、`tests/contracts/test_contract.py`）零 diff。

### 12.1 实现摘要（`src/resualign/job_library/__init__.py`，+62/-12）

- 新增纯 helper `_aligned_application_status(existing_status, job_status)`（`__init__.py:549-576`）：仅当 job 当前 canonical 阶段 ∈ `{applied, interview, offer}`、application 当前 canonical 状态 ∈ `{offer, withdrawn, rejected}` 且两者不同，返回 job 当前活跃阶段；否则 `None`。不按 `revive` 请求标志分支：非 revive delivered append-only 下 job 仍为 `withdrawn`/`offer`（不活跃或与 app 同值）→ 不触发；已处于 `interview` 等后者不降级。
- `upsert_job_application` existing 分支（`__init__.py:2846-2897`）：
  - Q1/Q2：调用同一 helper 对齐 `job_applications.status`（覆盖并取代原 #224 仅 `rejected` 判断，覆盖 `withdrawn`/`offer`/`rejected` → job 活跃阶段）。
  - Q3=A：`requested_applied = (applied_at or "").strip()`；新行与 `library_jobs.applied_at` 回填继续用 `requested_applied or today`（job 侧时间戳语义不变）；existing 行 `effective_applied = requested_applied or existing.applied_at or applied`（未显式传保留原投递日期，显式传仍覆盖）。
  - Q5=A：existing 行 `effective_channel = channel.strip() or existing.channel`（未显式传保留原渠道，显式传仍覆盖）；`outcome_at` 不在 UPDATE 列中，维持 #224 保留历史值；`notes` 维持原 `notes or existing.notes`。
- `_sync_application_for_status` existing 分支（`__init__.py:2741-2757`）：共用同一 helper；当 `target == "applied"` 且 helper 命中时追加 `status = ?`；`target ∈ ("interview","offer")` 原 `status`/`outcome_at` 赋值与 `applied_at` 保留口径不变；`withdrawn/rejected` 分支不变。
- 未改：`_resolve_job_update_lifecycle`（#226/B20-A/B20-D 守卫与 422 文案）、`_persist_job_update`（`should_snapshot`/`_insert_application_snapshot`）、`bulk_update_status`（B20-D 零改动）、`status_lifecycle.py`、router `jobs.py`、`schemas.py`、OpenAPI/contracts、gate/fixtures、前端、docs/ADR；无 schema/迁移/存量回填（Q4=A/Q6=A）。

### 12.2 新增测试（仅追加，零既有断言改动）

- `tests/api/test_job_applications_api.py`（34 → 42，+8）：
  - `test_revive_delivered_withdrawn_to_applied_aligns_application_and_keeps_facts`
  - `test_revive_delivered_offer_to_applied_aligns_application_and_keeps_facts`
  - `test_revive_rejected_to_applied_keeps_original_applied_at_and_channel`
  - `test_revive_applied_with_explicit_applied_at_updates_both_job_and_application`
  - `test_revive_delivered_withdrawn_to_interview_keeps_application_aligned`（Q2=A 回归锁）
  - `test_patch_non_revive_delivered_withdrawn_to_applied_keeps_terminal_status_and_date`（A 票对照 + Q3/Q5=A）
  - `test_patch_non_revive_delivered_offer_to_applied_keeps_offer_status_and_facts`（A 票对照 + Q3/Q5=A）
  - `test_revive_delivered_withdrawn_to_applied_timeline_has_no_stale_outcome`（消费者 timeline）
- `tests/api/test_application_funnel_api.py`（3 → 4，+1）：`test_funnel_after_revive_offer_to_applied_reflects_applied_status`
- `tests/storage/test_job_applications.py`（22 → 32，+10）：
  - `test_upsert_job_application_aligns_terminal_status_after_revive_at_store[withdrawn|offer|rejected]`（3）
  - `test_sync_job_application_status_applied_aligns_after_revive_at_store[withdrawn|offer|rejected]`（3）
  - `test_upsert_job_application_preserves_applied_at_without_explicit_date`
  - `test_upsert_job_application_preserves_channel_when_not_provided`
  - `test_upsert_job_application_does_not_align_when_job_stays_terminal[withdrawn|offer]`（2）
- 相关文件收集计数（`--collect-only -q` 实测）：`test_job_applications_api.py` 42、`tests/storage/test_job_applications.py` 32、`test_application_funnel_api.py` 4；其余基线文件不变：`test_pipeline_board.py` 12、`tests/storage/test_status_lifecycle.py` 26、`test_timeline_followup.py` 8、`test_kanban_transitions.py` 23、`tests/contracts/test_contract.py` 8、`test_local_ingest_snapshots.py` 11。新增总计 +19。

### 12.3 行为级红（基线生产代码 + 保留新测试）与转绿

- 采集方式：保存生产 diff 后 `git checkout 9475443 -- src/resualign/job_library/__init__.py`（基线实现），保留全部新测试运行；随后 `git apply` 恢复修复。
- **基线红命令**：
  `PYTHONPATH=src python -m pytest tests/api/test_job_applications_api.py tests/api/test_application_funnel_api.py tests/storage/test_job_applications.py -q -k "revive_delivered_withdrawn_to_applied_aligns or revive_delivered_offer_to_applied_aligns or revive_rejected_to_applied_keeps_original or revive_applied_with_explicit or revive_delivered_withdrawn_to_interview_keeps or patch_non_revive_delivered_withdrawn_to_applied_keeps or patch_non_revive_delivered_offer_to_applied_keeps or timeline_has_no_stale_outcome or funnel_after_revive_offer or aligns_terminal_status_after_revive or sync_job_application_status_applied or preserves_applied_at_without or preserves_channel_when_not or does_not_align_when_job_stays"`
  → **`18 failed, 1 passed, 59 deselected in 59.30s`**，exit 1。唯一基线即绿者为 `test_revive_delivered_withdrawn_to_interview_keeps_application_aligned`（Q2=A 要求的已对齐回归锁）。
- 红失败语义（实测断言摘录，匹配 §5 AC1）：
  - status 漂移：`assert 'withdrawn' == 'applied'`（API withdrawn revive、store upsert/sync withdrawn）；`assert 'offer' == 'applied'`（API offer revive、funnel offer row、store upsert/sync offer）；`assert 'rejected' == 'applied'`（store sync rejected）。
  - `applied_at` 被改写：`assert '2026-12-16' == '2026-11-01'`（withdrawn/offer/rejected revive 与显式日期用例、非 revive 对照、store 对齐/非对齐）；`assert '2026-12-16' == '2026-10-28'`（无显式日期 upsert 保留原日期）。
  - 渠道清空：`assert '' == '官网'`（无 channel upsert 保留）。
  - timeline 残余旧终态：`assert not [{'kind': 'outcome', 'label': '投递结果：withdrawn', ...}]`。
- **修复后同命令**：`19 passed, 59 deselected in 20.74s`，exit 0。

### 12.4 验证读数（HEAD `a831900` 内容，2026-12-16）

| 命令（仓库根，`PYTHONPATH=src`） | 实测结果 |
| --- | --- |
| `python -m pytest tests/ -q`（全量） | **1585 passed, 7 skipped in 457.48s (0:07:37)**，exit 0（基线 1566 passed + 新增 19 = 1585；skipped 持平 7） |
| `pytest` 相关子集 8 文件（§6 第 2 条） | **155 passed in 114.13s (0:01:54)**，exit 0（基线 136 + 19） |
| 新增用例精确 filter（§12.3） | 19 passed in 20.74s，exit 0 |
| `python -m pytest -n auto --cov=resualign --cov-report=term-missing --cov-fail-under=85 tests/` | **1585 passed, 7 skipped in 191.78s (0:03:11)**；`TOTAL 12252 1296 89%`；`Required test coverage of 85% reached. Total coverage: 89.42%`；exit 0 |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | `All checks passed!`，exit 0 |
| `PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check` | `✓ 分层棘轮通过（违规 0 项，循环 0 项，api_module._ 站点 0 处）`，exit 0 |
| `npm install --prefix tests/frontend --no-audit --no-fund` + `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | `tests 747 / pass 747 / fail 0`，exit 0（注：`tests/frontend/node_modules` 为本地安装、git 忽略，不在 diff） |
| `node tests/frontend/imports-check.mjs` | `import graph OK`，exit 0 |
| `git diff --name-only origin/main` | 仅 5 个 Allowed paths（见本节头）；敏感路径命令输出为空 |
| `git status --short`（`a831900` 后） | 空（仅 §12 文档追加在下一提交中） |

### 12.5 与既有口径/相邻票核对

- #226 / B20-A：`tests/api/test_job_applications_api.py`（#226 两用例 + B20-A 全部用例）与 `tests/storage/test_job_applications.py`（#226/B20-A 全部用例）原样通过；never-delivered 422 文案与无副作用未变。
- B20-D：`tests/api/test_kanban_transitions.py`（含 delivered bulk `withdrawn→applied` 保持 withdrawn、`withdrawn→interview` 对齐、`offer→applied` 保持 offer、append-only 重记）23 tests 原样通过；`bulk_update_status` 零 diff。
- A 票/#224 对照：#224 `test_revive_rejected_job_to_applied_aligns_application` 原样通过；`test_revive_delivered_withdrawn_keeps_existing_application` 原样通过（修复后额外满足 status/date/channel 对齐，未改其断言）；`test_patch_non_revive_delivered_withdrawn_to_applied_stays_append_only`、`test_patch_applied_at_only_delivered_withdrawn_stays_allowed` 原样通过。
- Q4 快照：未改快照写入；`tests/api/test_local_ingest_snapshots.py` 11 tests 原样通过；新增 B20-B 测试未对 revive legacy snapshot 行数作策略断言。
- Q6：无迁移/回填/存量数据操作；无真实 `data/`、日志、密钥读写。
- 遗留（按契约范围外）：B20-C（legacy snapshot revive 副作用）、bulk FSM 旁路、存量漂移行回填均未触碰，留原票/owner 后续裁决。
