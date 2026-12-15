# #226 — 从未投递的 withdrawn 岗位 revive 捏造 application（契约已冻结 v1.0）

- 仓库：`shing26/ResuAlign-Lite`
- 缺陷票：issue #226「fix(jobs): reviving a never-delivered withdrawn job fabricates an application」
- 勘察基线（实测）：`origin/main` = `822aba71a4246001052e5892a2d4b9f2a121f53c`（= 当前分支 HEAD；开工 `git fetch origin` 后确认，`git status --short` 干净）
- 工作区：`D:\orca\workspaces\ResuAlign-Lite\b19-ra226-recon`，分支 `shing26/b19-ra226-recon`
- 关联：issue #224 / PR #225、`plans/224-revive-rejected-fact-source.md`、`plans/design-b5-ra-applied.md`、`plans/b6-ra-rejected.md`、ADR-0027、ADR-0067
- 状态：**已冻结 v1.0（2026-12-16）。owner 裁决 Q1=A、Q2=A、Q3=A、Q4=A、Q5=A（全部取推荐，item 218 事件 e3484）。Q1=A never-delivered 的 withdrawn revive 到 applied/interview 一律 422 拒绝、不建 application 不改状态；Q2=A 守卫放 store 生命周期层（`_resolve_job_update_lifecycle`/`update_job` 写库前检查，抛 StatusTransitionError，router 现有映射自动 422）；Q3=A 投递事实仅以 `job_applications` 行存在为准（ADR-0067 单一事实源）；Q4=A 覆盖 revive→applied + interview 两目标，授权精确改写 `tests/api/test_pipeline_board.py:382-399`（准备步骤改为先记录投递再 revive，保留 200/rejected_at 断言），相邻缺陷（非 revive withdrawn→applied 建行、delivered withdrawn/offer revive→applied 状态漂移、revive 写 legacy snapshot、bulk 路径）另开票不在本 PR 改；Q5=A 存量脏数据默认不清理不迁移，修复记录如实说明。实现方按本契约开工。**

---

## 1. 背景与纵切

#225 的独立验证报告（AC4 字面条款）记录：base `e585419` 与 `main` 均存在既有缺口——一个从未投递的岗位（`draft`，没有任何 `job_applications` 行）先「放弃」为 `withdrawn`，再显式 `revive` 到「已投递」（`applied`），会凭空创建一行 `job_applications` 投递事实，用户可见错误申请痕迹。issue #226 要求二选一：revive 到 applied 不创建 application，或明确把 revive→applied 视为用户声明投递并在 API/文案说明。

同时，既有 `plans/224-revive-rejected-fact-source.md:44-45` 的 AC4 已写明：

> 4. 未投递岗位不得因 revive 凭空创建 application；`withdrawn` 的既有行为与 base 一致。

`plans/design-b5-ra-applied.md:33`（AC3）要求「不为从未投递的岗位凭空创建投递记录」；同文件 `:49` Forbidden 明确「为『放弃』凭空造投递」。

### 纵切（当前调用链）

```
PATCH /api/jobs/{id} {status, revive}
  └─ api/routers/jobs.py:823 update_library_job
       ├─ :835 context._jobs.update_job(..., status=req.status, revive=req.revive)
       │    └─ job_library/__init__.py:1951 update_job
       │         ├─ :2029-2033 _resolve_job_update_lifecycle(..., revive=revive)
       │         │    ├─ :524-535 非 revive 且目标 applied 且当前非 draft → append-only
       │         │    ├─ :537-541 validate_status_transition(current, status, revive)
       │         │    └─ :542-558 status_lifecycle_fields + revive 保留终态时间戳
       │         └─ :2044-2056 _persist_job_update
       │              ├─ :2076-2078 target applied → should_snapshot
       │              ├─ :2120-2124 UPDATE library_jobs
       │              └─ :2131-2159 若存在 final_draft → 写 legacy application_snapshots
       ├─ :846-856 计算 target_status / sync_status
       ├─ :859-863 sync_status == 'applied' → upsert_job_application(...)
       │    └─ job_library/__init__.py:2680 upsert_job_application
       │         └─ :2712-2729 existing is None → 无条件 INSERT job_applications
       ├─ :864-867 其他投递后状态 → sync_job_application_status(...)
       │    └─ job_library/__init__.py:2546 _sync_application_for_status
       │         └─ :2590-2617 existing is None 时：仅 guard target==applied && current==withdrawn；其余无条件 INSERT
       └─ :870-873 applied/interview/offer 必须拿到事实源行，否则 404
```

---

## 2. 现状（全部 file:line）

### 2.1 状态机与 revive 语义

- 转移矩阵 `src/resualign/job_library/status_lifecycle.py:25-34`：`withdrawn`、`rejected`、`offer` 是终态（`:36` `TERMINAL_DELIVERY_STATUSES`）；`draft` 可直接进入 `withdrawn`（`:26`），因此存在「无投递事实的 withdrawn」。
- `validate_status_transition` `src/resualign/job_library/status_lifecycle.py:62-85`：普通路径只允许矩阵内前向/跳级；`revive=True` 时只要 `current` 是终态且 `target` 非终态即放行（`:79-80`）。因此 `withdrawn → applied` / `withdrawn → interview` 在 revive 下合法；`withdrawn → offer` 仍是 422（`offer` 本身是终态；实测确认，见 §2.4）。
- `status_lifecycle_fields` `src/resualign/job_library/status_lifecycle.py:130-194`：
  - `target=applied`：`applied_at = current.applied_at or today`，并清 `offer_at/rejected_at/interview_stage`（`:167-171`）；
  - `target=interview`：同样写 `applied_at`（`:173-177`）；
  - `target=withdrawn/rejected`：写 `rejected_at` 并清跟进字段（`:186-192`）。
- `_resolve_job_update_lifecycle` `src/resualign/job_library/__init__.py:509-562`：
  - `:524-535`：`not revive` 且目标 canonical `applied` 且当前不是 `draft` → 视为 append-only 重记投递，直接返回，**不调用 `validate_status_transition`**；
  - `:537-541`：其余情况校验转移；
  - `:554-558`：`revive` 且当前是终态时，`pop` 掉 `offer_at/rejected_at` 以保留历史值（与 ADR-0027 `docs/adr/0027-delivery-loop-job-single-source.md:19-27` 的「曾经到过」语义一致）。
- `update_job` `src/resualign/job_library/__init__.py:1951-2058`：`revive` 参数在 `:2006`；`:2029-2033` 调用生命周期解析；`:2044-2056` 持久化并传 `status=updates.get("status")`（`:2055`）。
- `_persist_job_update` `src/resualign/job_library/__init__.py:2060-2160`：
  - `:2076-2078`：`status` 为 `applied` 即 `should_snapshot=True`（即使这次是 revive）；
  - `:2131-2159`：若有 `final_draft`，写入 legacy `application_snapshots`（ADR-0067 决策 4 已冻结该表，但 revive 也会触发）。
- `src/resualign/api/schemas.py:106`：`JobUpdateRequest.revive: bool = False`，注释 `:103-105` 说明「显式重新打开，允许从终态（offer/withdrawn）回退到非终态」。

### 2.2 PATCH 路由与事实源写入点

- `src/resualign/api/routers/jobs.py:823-874` `update_library_job`：
  - `:835` 调用 `update_job(..., revive=req.revive)`，`UserStoreError` → 409（Duplicate）或 422（`:836-839`）；
  - `:846-856`：`target_status = canonical_status(req.status)`；`post_delivery = ('applied','interview','offer','withdrawn','rejected')`（`:848`）；命中则 `sync_status = target_status`（`:849-850`）；无显式状态但带 `applied_at` → `sync_status='applied'`（`:851-854`）；否则空；
  - `:857-867`：`sync_status == 'applied'` **专走 `upsert_job_application`**（`:859-863`）；其余走 `sync_job_application_status`（`:864-867`）；
  - `:868-873`：事实源抛错 → 422；`withdrawn/rejected` 允许返回 `None`（no-op），`applied/interview/offer` 返回 `None` → 404。
- `JobLibraryStore.get_job_application` `src/resualign/job_library/__init__.py:2449-2460`：按 `(tenant_id, job_id)` 读取唯一 application 行。
- `upsert_job_application` `src/resualign/job_library/__init__.py:2680-2774`：
  - `:2702-2706` 读取 job（**此时 job 状态已被 `update_job` 写成目标状态**）；
  - `:2712-2716` 查 `existing`；
  - `:2717-2729` `existing is None` → **无条件 INSERT** `job_applications`，status 固定 `'applied'`，`applied_at` 来自参数或今天（`:2698`）；**没有任何前置判断「该 job 此前是否投递过」或「本次是否 revive」**；
  - `:2730-2744` 仅 #224：已有 application 的 canonical 状态为 `rejected` 且岗位当前为 `applied/interview/offer` 时对齐 status（不重写 `outcome_at`，符合 `plans/224-revive-rejected-fact-source.md:19-23`）；
  - `:2745-2755` 更新已有行证据/渠道/applied_at/notes；
  - `:2756-2768` 若 job 无 `applied_at` 则补；若 job 当前为 `""/draft/未投递` 才把岗位投影改为 `'已投递'`。
- `_sync_application_for_status` `src/resualign/job_library/__init__.py:2546-2645`：
  - `:2561-2563` 仅处理 `applied/interview/offer/withdrawn/rejected`；
  - `:2570-2585` `withdrawn/rejected` 仅更新已存在 application，`existing is None` 直接 return；
  - `:2590-2596` `existing is None` 时，**唯一守卫是** `if target == "applied" and current == "withdrawn": return`；但 `current = canonical_status(job["status"])` 读的是调用时的 job 行：
    - 在 router PATCH 路径，`sync_job_application_status` 在 `update_job` 之后调用，`job["status"]` 已是 `applied/interview`，守卫不会命中（且 `applied` 根本不走这条路径）；
    - 在 bulk 路径，传入的是更新前 `row`（append-only 分支 `:3142`）或更新后 `updated_row`（普通分支 `:3203`），语义与 router 不一致；
  - `:2597-2600` `target == "applied"` 且 current 为 `interview/offer` 时保留更高阶段 status；
  - `:2606-2617` 除上述外，`existing is None` → INSERT（`interview` 也会创建，见 §2.4）。
- `update_job_application_outcome` `src/resualign/job_library/__init__.py:2776-2827`：`existing is None` 返回 `None`（`:2799-2800`，路由 404）；rejected 终态 guard 在 `:2801-2804`（B6-RA）。不是本 bug 入口。
- `bulk_update_status` `src/resualign/job_library/__init__.py:3037-3207`：`withdrawn` 没有终态 guard（只在 `:3092-3106` 保护 `rejected` 不可离开、`:3107-3121` 保护不得进入 `rejected`）；`withdrawn → interview` 的批量移动也可能走到 `_sync_application_for_status` 的 `existing is None` 创建分支（相邻观察，非 #226 入口）。

### 2.3 复现路径（代码级，与 issue 一致）

复现序列与实测（隔离 temp DB + `TestClient`，未读取真实数据目录/真实日志）：

1. `POST /api/jobs` 新建岗位（`draft`，无 application）。
2. `PATCH /api/jobs/{id}` `{"status": "withdrawn", "rejected_at": "2026-12-01"}`：
   - `update_job` → `_resolve_job_update_lifecycle` 校验 `draft → withdrawn` 合法（`status_lifecycle.py:26`），写 `status='withdrawn'`、`rejected_at='2026-12-01'`（`status_lifecycle.py:186-192`）；
   - router `target_status='withdrawn'`（`jobs.py:847-850`）→ `sync_job_application_status` → `_sync_application_for_status` 目标 withdrawn、`existing is None` → return（`:2570-2572`）；router 允许 no-op（`:872`）。
   - 实测：HTTP 200；job `status=withdrawn`、`applied_at=None`、`rejected_at=2026-12-01`；`GET /application` = 404。
3. `PATCH /api/jobs/{id}` `{"status": "applied", "revive": true}`：
   - `update_job` → `_resolve_job_update_lifecycle`：`revive=True` 使 `:524` append-only 分支不进入；`validate_status_transition(withdrawn, applied, revive=True)` 放行（`status_lifecycle.py:79-80`）；`status_lifecycle_fields` 写 `applied_at=today`（`:167-171`）；`:556-558` pop 掉 `rejected_at` 保留旧放弃日期；`_persist_job_update` 更新 `library_jobs`（`status='applied'`, `applied_at='2026-12-16'`, `rejected_at='2026-12-01'` 保留），若已有定稿还写 legacy `application_snapshots`（`:2076-2078`, `:2131-2159`）；
   - 回到 router：`target_status='applied'`（`jobs.py:849-850`）→ `sync_status='applied'` → `:859-863` 调 `upsert_job_application`；
   - `upsert_job_application` 读到 job 已是 `applied`，`existing is None`（`:2712-2716`）→ `:2717-2729` 无条件 INSERT `job_applications(status='applied', applied_at=today)`；
   - router `:872` 拿到非 None 行，返回 200。
   - 实测：HTTP 200；job `status=applied`、`applied_at=2026-12-16`、`rejected_at=2026-12-01`；`GET /application` = **200**，`status=applied`、`applied_at=2026-12-16`；funnel `applications` 计数 +1。

**根因定位**：router 的 `applied` 分支（`jobs.py:859-863`）直接调用 `upsert_job_application`，而 `upsert_job_application` 对 `existing is None`（`__init__.py:2717-2729`）没有「此前存在投递事实 / 本次不是 revive」的前置条件；唯一针对「未投递不建行」的守卫在另一条函数 `_sync_application_for_status:2593-2596` 中，既不在 `applied` 路径上，又在更新后读取 job 状态而不自知 revive 前的状态，无法拦住该路径。

### 2.4 同根因变体与相邻实测

均为同一隔离 temp DB 实测（日期为运行时系统日 `2026-12-16`）：

| 场景 | 现状实测结果 | 代码依据 |
| --- | --- | --- |
| draft → withdrawn → revive **interview** | 200；job `interview`；`GET application` **200**，`status=interview`, `applied_at/outcome_at=2026-12-16` | router `:864-867` → `sync_job_application_status` → `_sync_application_for_status:2590-2617`（守卫只匹配 `target=="applied" && current=="withdrawn"`，interview 不匹配，直接 INSERT） |
| draft → withdrawn → revive **draft** | 200；job `draft`；application 404（无捏造） | `target_status='draft'` 不在 `post_delivery`（`jobs.py:848-856`），`sync_status=''` |
| draft → withdrawn → revive **offer** | **422**；状态仍 `withdrawn`；application 404 | `offer` 是终态，`status_lifecycle.py:79-80` 要求 target 非终态；与 issue「相关观察」中的 revive→offer 非同一路径（需经 interview 前进） |
| 已投递（`POST /application`）→ application `withdrawn` → revive **applied** | 200；job `applied`；**application 仍为 `withdrawn`**（job/事实源漂移） | `upsert_job_application:2730-2755` 仅对 `rejected` 做 #224 对齐；existing status 为 withdrawn 时不改 status |
| 已投递 applied → offer → revive **applied** | 200；job `applied`、`offer_at` 保留；application 仍 `offer`（同类漂移） | 同上，只有 #224 rejected 对齐分支 |
| `draft → withdrawn` 时显式带 `applied_at=2026-11-01` → revive applied | 200；job `applied_at=2026-11-01`；application 新建 `applied_at=2026-12-16`（不一致） | `upsert_job_application:2697-2699` 用请求参数/today，不读 job 已有 `applied_at` |
| 已有定稿的 draft → withdrawn → revive applied | 200；`job_applications` 1 行 + legacy `application_snapshots` **1 行**（两处同步生成） | `update_job:2044-2056` → `_persist_job_update:2076-2078,2131-2159`；`jobs.py:861` → `upsert:2717-2729` |
| **非 revive**：draft → withdrawn → `PATCH {"status":"applied"}` | **200**；job 仍 `withdrawn`；`GET application` **200** `status=applied` | `_resolve_job_update_lifecycle:524-535` append-only 分支（当前非 draft 且非 revive），`skip_status=True`（`:2036-2038`）不写 job 状态；router 仍按 `target_status='applied'` 走 `upsert:2717-2729` |
| 已投递 → 申请结果 `rejected` → revive applied | 200；application `status` 对齐 `applied`；`outcome_at` 原值保留 | #224 实现 `__init__.py:2732-2744`；`plans/224:19-23` 明确不重写历史值（issue 相关观察所述字段语义歧义仍在） |

> 说明：以上为同一服务事务语义下的代码级/临时库实测；`revive→applied` 后旧 `rejected_at` 被保留（ADR-0027 语义），因此 issue 观察的 `outcome_at` / `rejected_at` 字段歧义是 #224 明确保留历史的既有行为，本票不擅自改变。

### 2.5 既有测试、契约与口径

- `tests/api/test_job_applications_api.py:241-252` `test_patch_withdrawn_never_creates_an_application`：锁住 draft→withdrawn no-op、application 404、funnel 0。
- `tests/api/test_job_applications_api.py:352-380` `test_revive_rejected_job_to_applied_aligns_application`：#224 回归（先有 application，rejected→applied→interview）。不覆盖 never-delivered。
- `tests/api/test_job_applications_api.py:383-394` `test_patch_rejected_on_draft_is_rejected_and_creates_nothing`：draft→拒信 422 且不建行。
- `tests/api/test_pipeline_board.py:337-358` `test_patch_status_revive_allows_terminal_to_nonterminal`：draft→offer→revive applied，断言 `offer_at` 保留；该路径已有 application（draft→offer 的 sync 建行），推荐守卫下应继续 200。
- `tests/api/test_pipeline_board.py:360-379` `test_patch_status_revive_rejects_non_terminal_backward`：非终态回退即使 revive 仍 422（不变）。
- `tests/api/test_pipeline_board.py:382-399` `test_patch_status_revive_from_withdrawn`：**当前正是 draft→withdrawn（无 application）→revive interview，断言 200 + `rejected_at` 保留且未断言 application**；与推荐口径（拒绝 never-delivered revive）直接冲突，需 owner 授权精确改写（见 §5 AC6 / §10 Q4）。
- `tests/storage/test_status_lifecycle.py:319-333`：纯 FSM 的 revive 用例（`withdrawn→interview`、`withdrawn→draft`、`rejected→applied` 允许；非终态回退不允许），不含投递事实维度。
- `tests/storage/test_job_applications.py:18-31`：`upsert_job_application` 无定稿 unbound 语义；`:33-51` 绑定版本；`tests/api/test_job_applications_api.py:137-166`：legacy PATCH applied 记录投递/无定稿 unbound。
- `tests/contracts/test_contract.py:134,178-186`：OpenAPI 黄金/当前快照锁定（`contracts/openapi-v1.json` / `contracts/openapi-current.json`）；本修复预期不改 schema，不应有 diff。
- ADR 口径：`docs/adr/0027-delivery-loop-job-single-source.md:19-27`（单向前进 + revive 回退保留终态时间戳）；`docs/adr/0067-job-application-spine.md:17-39`（`job_applications` 为唯一事实源；`library_jobs` 为投影）；同文件 `:59-69` B6-RA 修订（`rejected` 终态、仅显式 revive 可离开）。
- 前端：`src/resualign/static/` 内 grep 不到 `revive` / 「重新打开」交互（本仓无 revive UI；目前仅 API/测试可达）。若选口径 C（视为声明投递）需明确「API/文案」落在哪里（API 文档/用户手册/响应字段），当前无现成前端文案可改。

### 2.6 测试基线（实测，2026-12-16，HEAD `822aba71a4246001052e5892a2d4b9f2a121f53c`）

| 命令 | 结果 |
| --- | --- |
| `PYTHONPATH=src python -m pytest tests/ -q` | **1525 passed, 7 skipped in 671.71s**（exit 0） |
| `PYTHONPATH=src python -m pytest tests/api/test_job_applications_api.py tests/api/test_pipeline_board.py tests/storage/test_job_applications.py tests/storage/test_status_lifecycle.py tests/contracts/test_contract.py -q` | **69 passed in 92.01s**（exit 0） |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | **All checks passed!** |
| `PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check` | **分层棘轮通过（违规 0 项，循环 0 项，api_module._ 站点 0 处）**（exit 0） |

> 全量测试较慢（约 11 分钟），实现阶段的验证需预留时间；不抄旧快照，以上均为现场实测。前端测试本轮未改前端，未列入此次勘察实测；门禁命令见 §6。

### 2.7 阻塞与降级（含已有脏数据）

**阻塞项（需 owner 裁决后才能在 v2 冻结 / 开工）**

1. **Q1 产品语义未定（硬阻塞）**：issue #226 明确「二选一，需产品拍板」。在 owner 答复前不得冻结契约或实现。若选「revive 不落事实源」还需决定是「422 拒绝」还是「允许岗位状态变更但不建行」（§10 Q1 的 A/B/C）。
2. **Q4 范围与既有测试改写授权（硬阻塞）**：`tests/api/test_pipeline_board.py:382-399` 现有用例断言 never-delivered 的 withdraw→revive interview=200；若采用推荐 A（422），必须 owner 书面授权对该用例做**精确场景替换**（先记录投递再 withdraw 后 revive，保留 `rejected_at` 断言），不得删除/弱化其它断言。是否同时把 revive→interview 纳入本轮、以及相邻路径是否另开票，也需 owner 定。
3. **Q5 存量脏数据清理（阻塞交 owner，不自作主张）**：
   - 本修复只能防止**未来** revive 捏造，不能追溯证明/清理已有行。`job_applications` 表（迁移 49，`src/resualign/job_library/__init__.py:1134-1148`）**没有 origin/source 字段**，无法确定性区分「revive 捏造行」与「真实投递但无定稿的 unbound 行」或「旧数据」。
   - 可能的只读启发式（仅供 owner 判断是否盘点，不能作为自动删除依据）：job 当前处于 `applied/interview` 且 `rejected_at` 非空（revive 保留的关闭日期），同时 `job_applications.created_at` 日期不早于 `rejected_at` 日期；同日及历史脏数据会产生误判。
   - 本次勘察只在隔离 temp DB 探测，**没有读取/统计真实实例的 `data/`**，因此不能声称真实库存在多少脏行。
   - 结论：默认**不自动清洗、不迁移、不删行**；若 owner 认为必须清理，另行授权只读盘点/人工确认/带备份的运维任务（见 §10 Q5），与本窄修分开。
4. **Q2/Q3 实现层与事实判定未定**：推荐 A 为 store 生命周期守卫 + 仅以 `job_applications` 行存在为投递事实；若 owner 选 B/C 需改 AC/Allowed paths（如 router 守卫或 `upsert` 语义）。

**降级与残余风险（诚实标注，不冒充已解决）**

- 若仅按票面字面修 `revive→applied`，`revive→interview` 仍会经 `_sync_application_for_status:2590-2617` 捏造 application（同根因，已实测）；契约推荐一并覆盖，但最终以 owner Q4 为准。
- 相邻路径非本票根因，若本轮不纳入，仍存在：
  - **非 revive** `withdrawn → applied`（`revive=false`）会 append-only 返回 200、岗位保持 `withdrawn`、却经 router `upsert:2717-2729` 建 application（实测）；
  - 已投递后 `withdrawn`/`offer` 再 revive 到 `applied`，application 状态不跟随（只对齐 #224 的 `rejected`）；
  - revive applied 仍有定稿时写 legacy `application_snapshots`（`_persist_job_update:2131-2159`）；
  - 批量 `/api/kanban/bulk-status` 无 `withdrawn` 终态保护，`withdrawn→interview` 可能经 `_sync_application_for_status` 建 application。
  以上建议在 Q4 中明确「本轮/另开票」，未获扩大授权不得顺手改。
- 若 owner 选口径 C（把 revive 视为用户声明投递），需作为对 `plans/224:44-45` AC4 与 `plans/design-b5-ra-applied.md:49` 的**明确口径修订**留痕（ADR-0067 修订或新 ADR，须 owner 授权），并补 API/文案说明；否则与既有已采纳口径冲突，不能由实现方自行改写。

---

## 3. 修复面候选（窄）与推荐

### 候选 1（推荐）：revive 侧按投递事实守卫（store 生命周期层）

- 位置：`src/resualign/job_library/__init__.py::_resolve_job_update_lifecycle`（`:509-562`）或 `update_job` 在 `:2029-2033` 解析后、写库前；利用已读取的 `current` 与 `store.get_job_application(tenant_id, job_id)` 判断。
- 规则（按 Q1=A 推荐口径）：当 `revive=True`、`canonical_status(current["status"]) == "withdrawn"`、目标 canonical 状态 ∈ `{applied, interview}`，且**更新前**不存在 `job_applications` 行 → 抛 `StatusTransitionError` / `UserStoreError`（路由 `jobs.py:836-839` 已映射 422）。不写 `library_jobs`，不写 `application_snapshots`，不写 `job_applications`。
- 为何先看 `current` 再抛：此时 job 尚未更新，`applied_at` 仍是空、`rejected_at` 保留；不会产生「岗位已变成 applied 但无事实源」的悬空态，维护 B5 AC4 漏斗/看板同口径。
- 影响：
  - 既有 `test_patch_status_revive_from_withdrawn`（`tests/api/test_pipeline_board.py:382-399`）需精确改写场景（需 owner 授权）；纯 FSM 测试 `tests/storage/test_status_lifecycle.py:319-333` 不变（若守卫留在 store 而非纯 `validate_status_transition`）；
  - #224 `test_revive_rejected_job_to_applied_aligns_application`、`test_patch_status_revive_allows_terminal_to_nonterminal`（draft→offer 有 application 行）继续通过；
  - 不新增迁移/字段；router/前端无改动；`UserStoreError` 已是错误契约的一部分（`#100` JSON error body）。
- 理由：最窄且原子（在持久化之前拒绝，不会产生任何侧表写入）；覆盖所有调用 `update_job` 的入口而非只堵 HTTP 路由；无需改变已采纳的 FSM 纯函数语义。

### 候选 2：补状态机转换约束（纯 FSM 层）

- 若在 `status_lifecycle.validate_status_transition`（`:62-85`）直接禁止 `withdrawn → applied/interview` 即使 `revive=True`，会误伤「确实投递过、随后 withdrawn、再 revive」的合法场景；FSM 纯函数拿不到投递事实，必须新增参数/上下文（等于把候选 1 的判断上移）。
- 若仅新增状态机辅助函数并在 store 调用，与候选 1 等价但多一层；推荐把纯 FSM 保持状态维度、delivery fact 守卫放 store 生命周期解析（候选 1）。
- 影响：若改 `validate_status_transition` 签名/默认行为，`tests/storage/test_status_lifecycle.py:319-333` 及可能的其他调用方需同步，扩散大于收益。

### 候选 3：修 application 写入前置（`upsert_job_application` / `_sync_application_for_status`）

- `upsert_job_application` 同时承担显式「记录投递」（`POST /api/jobs/{id}/application`，`jobs.py:731-750`）与 legacy PATCH applied（`jobs.py:859-863`）两个语义；`existing is None` 无条件 INSERT 是共同症状点，但不能简单禁止创建（会破坏 `tests/api/test_job_applications_api.py:62-110` 的未绑定真实投递记录）。
- 需要上层传入「本次是 revive / 是否允许新建」信号；否则要依赖更新后 job 状态，无法区分 `draft→applied`（合法投递）与 `withdrawn→revive applied`（同被更新为 applied）。
- 若只做 router 前置检查（在 `jobs.py:834` 之前读 pre-state + application），改动集中 API 层、不碰 store 内部；风险是 store 直调（测试/其他服务入口）绕过，且与 `update_job` 之间存在两个连接/时间窗（虽个人应用单线程为主）。
- 评价：可作为后续纵深防御（例如 `_sync_application_for_status` 的 never-delivered 守卫统一化），但单用不如候选 1 收敛；若 Q2 owner 选 B（router 前置）则需调整 §4 允许 `jobs.py`。

### 推荐结论

采用**候选 1（store 生命周期层 revive 守卫）+ Q1 推荐 A（422 拒绝）+ Q3 推荐 A（仅 `job_applications` 行存在即投递事实）**。理由：与 #224 AC4、B5 AC3/Forbidden、ADR-0067 单一事实源一致；最小 diff（单模块 `job_library/__init__.py` + 测试）；在持久化前拦截，不留岗位投影与事实源漂移；不新增 schema/迁移。若 owner 选择口径 C（revive 视为声明投递），则不设拒绝守卫，改为保留创建并补齐文档/文案与相邻漂移，需出 v2 重写 §5/§4。

---

## 4. Allowed paths（窄；精确匹配）

按 §3 推荐方案 v1 预列（实现必须在冻结后的 v2 按此执行；超出即停止回报）：

- `src/resualign/job_library/__init__.py`（唯一生产代码文件：生命周期守卫；store 级测试所需 helper 如已有 API）
- `tests/api/test_job_applications_api.py`（新增 revive never-delivered 行为/回归测试）
- `tests/api/test_pipeline_board.py`（仅允许精确更新 `test_patch_status_revive_from_withdrawn`：`:382-399`；需 Q4 owner 书面授权；不得改 `:337-379` 的其他 revive 断言）
- `tests/storage/test_job_applications.py`（新增 store 级守卫测试；不改既有断言）
- `plans/b19-ra-issue226.md`（本契约草案 → 冻结版 + 实施记录）

**不在 Allowed paths（golden/快照/外围，预期零 diff；出现需求即越界停止并回报）**：

- `contracts/openapi-v1.json`、`contracts/openapi-current.json`（本修复不改请求/响应 schema 形状；`tests/contracts/test_contract.py:134,178-186` 应原样绿）
- `tests/fixtures/gate/*`、`src/resualign/gate.py`（ADR-0041 漂移锁，与 job 状态无关）
- `docs/assets/*.svg`、`scripts/make_readme_figures.py`
- `src/resualign/api/routers/jobs.py`、`src/resualign/api/schemas.py`（推荐方案不需要：router 已把 `UserStoreError` 映射为 422；若 Q2 选 router 前置或 Q1 选 C，需 v2 明确加入后再改）
- `src/resualign/job_library/status_lifecycle.py`（推荐方案不改纯 FSM；若 Q2 选状态机签名变更，需 v2 加入）
- `docs/adr/**`（若 owner 要求记录口径修订，单独授权在 v2 加入；本草案不预授权）
- `src/resualign/static/**`、`tests/frontend/**`、`tests/extension/**`（当前无 revive UI；推荐方案不改前端）

---

## 5. Acceptance criteria（可核查；按 §10 Q1=A / Q2=A 推荐口径书写，owner 改选须先出 v2）

1. **行为级红（base `822aba71a4246001052e5892a2d4b9f2a121f53c`）**：新增测试
   - `tests/api/test_job_applications_api.py::test_revive_never_delivered_withdrawn_to_applied_creates_no_application`
   - `tests/api/test_job_applications_api.py::test_revive_never_delivered_withdrawn_to_interview_creates_no_application`
   对一个无 application 的 `draft` 岗位先 PATCH `withdrawn`（带 `rejected_at`），再 PATCH `{"status": "applied"|"interview", "revive": true}`。在 base 上现状为 200 + GET application 200（实测），测试断言目标行为，因此 base 上必须**红**；仅回退守卫实现保留测试时也须红。
2. **拒绝语义（推荐 A）**：上述两个请求返回 **422**，错误体为 JSON（含 `detail` 与 `request_id`，符合 #100 错误契约），`detail` 可读并包含「从未投递 / 不能重新打开」语义（如"从未投递的岗位不能重新打开为已投递/面试中；请使用记录投递或先重新打开为草稿"）；岗位保持 `canonical_status == "withdrawn"`，`applied_at` 仍为空，`rejected_at` 保持原值。
3. **无副作用**：上述 422 路径中，`job_applications` 行数不增加、`application_snapshots` 行数不增加（即使该岗位已保存 `final_draft`/版本）、`GET /api/jobs/{id}/application` 为 404、漏斗 `applications` 计数不变。
4. **合法路径不回归**：
   - 已有 application 的岗位走 `withdrawn`/`rejected`/`offer` → revive `applied`/`interview` 仍 200，application 行保持唯一（不重复 INSERT），`rejected_at`/`offer_at` 按 ADR-0027 保留；#224 `rejected→applied` 对齐与 rejected 终态 guard 原样通过（`tests/api/test_job_applications_api.py:319-380`）；
   - `POST /api/jobs/{id}/application`（有/无定稿 unbound/bound）、`draft → applied` 普通 PATCH、`draft → interview/offer` PATCH 仍按现有语义创建/刷新 application（`tests/api/test_job_applications_api.py:62-239`、`tests/storage/test_job_applications.py:18-51`）；
   - never-delivered `withdrawn → draft` revive 仍 200 且不建 application。
5. **投递事实判定（推荐 Q3=A）**：守卫只读更新前的 `job_applications` 行存在性（ADR-0067 单一事实源，`docs/adr/0067-job-application-spine.md:19-39`）；仅 `library_jobs.applied_at` 非空而无 application 行的异常组合不视为已投递（记录为数据不一致，不放开创建）；守卫不得在 `update_job` 写库/写 snapshot 之后才判断。
6. **既有测试精确更新（需 owner 授权）**：`tests/api/test_pipeline_board.py::test_patch_status_revive_from_withdrawn`（`:382-399`）原为 never-delivered 的 draft→withdrawn→revive interview 断言 200；授权后改为「先记录投递再 withdrawn 再 revive interview」以保留 `rejected_at` 保留语义并断言 200；不得删除/弱化同文件 `:337-380` 的 revive 测试及其他既有断言；新增 never-delivered 422 用例放 `test_job_applications_api.py`（或经授权新增独立函数）。
7. **Store 级覆盖**：新增 store 测试（`tests/storage/test_job_applications.py`）直接调用 `JobLibraryStore.update_job(..., revive=True)`，验证 never-delivered withdrawn→applied/interview 抛 `UserStoreError`（`StatusTransitionError` 子类）且 job 行/snapshots/applications 未变化；证明守卫不依赖 HTTP 路由。
8. **门禁与证据**：§6 全部命令通过；全量 pytest 通过且结果不少于实测基线 1525 passed / 7 skipped（新增用例后通过数应增加）；coverage ≥85%；ruff、modgraph、前端测试、imports-check 通过；`contracts/openapi-current.json` 与 `tests/fixtures/gate` 无 diff（合同/漂移锁测试通过）。证据绑定 `HEAD SHA` + `git status --short`；行为级红需记录「只回退实现、保留测试」的失败输出；由独立 Verifier 会话重跑全部验证命令。
9. **范围与数据**：只改 §4 Allowed paths；不改 schema/不新增迁移；不自动改写/删除历史数据；若 Q5 批准清理，另行任务并需备份 + 人工签收，不得在本实现内夹带。

---

## 6. Verification commands（仓库根，实测命令）

```bash
# 1) 全量后端回归（本次基线实测：1525 passed, 7 skipped in 671.71s）
PYTHONPATH=src python -m pytest tests/ -q

# 2) 受影响文件的快速回归（本次基线实测：69 passed in 92.01s）
PYTHONPATH=src python -m pytest \
  tests/api/test_job_applications_api.py \
  tests/api/test_pipeline_board.py \
  tests/storage/test_job_applications.py \
  tests/storage/test_status_lifecycle.py \
  tests/contracts/test_contract.py -q

# 3) CI Stage 2 同款覆盖率门槛（CI 用 -n auto；本机不可用则记录并改单进程）
PYTHONPATH=src python -m pytest -n auto --cov=resualign \
  --cov-report=term-missing --cov-fail-under=85 tests/

# 4) 静态与分层棘轮（本次基线实测全部通过；modgraph 需 UTF-8 输出）
python -m ruff check src/ tests/ benchmarks/ run.py
PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check

# 5) 前端/扩展回归（本轮预期无前端 diff，CI Stage 3 同款）
npm install --prefix tests/frontend --no-audit --no-fund
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
node tests/frontend/imports-check.mjs
```

> 若 PowerShell 环境执行，`PYTHONPATH=src` 改为 `$env:PYTHONPATH = "src"`，其余命令不变；上述基线数字均为 2026-12-16 在本 worktree 现场实测，不引用旧快照。

---

## 7. Forbidden

- 在 Q1/Q4 owner 答复并冻结 v2 之前实现、修改生产代码、提交、push 或开 PR（本次为只读勘察）。
- 删除/弱化既有断言、改写未授权的测试（尤其是 `tests/api/test_pipeline_board.py:337-379` 与 `tests/api/test_job_applications_api.py:241-394`）；跳过测试、关 lint/typecheck、伪造通过；Implementer 自宣通过。
- 放宽 B6-RA rejected 终态 guard、`update_job_application_outcome:2801-2804` 或 B5「放弃不凭空创建」口径；把 withdrawn 重新映射回 rejected。
- 修改 schema/新增迁移/新增列；迁移、批量改写或删除历史 `job_applications`/`library_jobs` 数据；未经 owner 授权做数据清理。
- 在推荐 A 口径下仍于 never-delivered revive 路径写 `job_applications` 或 legacy `application_snapshots`；或在写库后再拒绝导致岗位状态已变更。
- 顺手修改非 §4 Allowed paths 的文件（包括 `src/resualign/api/routers/jobs.py`、`status_lifecycle.py`、静态前端、OpenAPI 快照、gate 漂移文件、文档 ADR）。
- 把未覆盖的相邻路径（非 revive withdrawn→applied、delivered withdrawn→applied 漂移等）冒充已在本票修复；未实测的数字/证据不得写入实施记录。
- 写入真实数据/日志目录、读取/使用真实密钥、在证据中出现令牌；改动其他工作区（b4-ra-auth、b6-ra-rejected 等一律不碰）。

---

## 8. 影响评估（既有测试 / ADR 口径）

- **测试**：现有全量 `1525 passed, 7 skipped` 中，唯一预期需改的既有测试是 `tests/api/test_pipeline_board.py:382-399`（推荐 A 下）；其余 revive/application 测试按符号核对均可保持：
  - `test_patch_status_revive_allows_terminal_to_nonterminal`：draft→offer 已由 sync 创建 application 行，再 revive applied 满足事实条件，200 与 `offer_at` 保留不变；
  - `test_patch_status_revive_rejects_non_terminal_backward`：不变；
  - `tests/storage/test_status_lifecycle.py:319-333`：若守卫在 store 生命周期而非纯 FSM，不变；
  - `tests/api/test_job_applications_api.py` 全部既有用例：无 expect never-delivered revive 成功者（`#224` 测试已有 application）；
  - `test_funnel_matches_board_applied_and_beyond`（`tests/api/test_kanban_transitions.py:390-418`）：推荐 A 保持 filed 与漏斗一致，不受影响。
- **ADR/口径**：
  - ADR-0027（`:19-27`）revive 允许 terminal→non-terminal；推荐 A 对 `withdrawn` 且无投递事实的岗位增加前置拒绝，实质是 ADR-0067「job_applications 为唯一事实源」在 revive 路径的落实。是否需要把该细化写成 ADR 修订（ADR-0067 末尾追加「修订」或新 ADR）由 owner 决定；未经授权不改 `docs/`。
  - `plans/224:44-45` AC4 与 `plans/design-b5-ra-applied.md:33,49` 在推荐 A 下被满足而非推翻；若选口径 C，属于口径修订，必须新开 owner 授权的 ADR/契约修订，不能只在实现里悄悄改变。
  - 若选口径 B/C，OpenAPI 仍无需变更（无 schema 改动；若要加响应字段/警告字段则另需 `contracts/openapi-current.json` 更新与授权，不在本 v1 Allowed paths）。

---

## 9. 实施顺序（owner 答复 §10 并冻结 v2 后）

1. **Owner 裁决薄**：答复 §10 Q1–Q5（尤其 Q1 语义、Q4 范围/既有测试授权、Q5 是否另做脏数据处置）；协调方据此修订本文件为 v2 冻结稿（更新 Allowed paths/AC/Forbidden）。
2. **Implementer 隔离**：在独立 worktree/分支（非本勘察工作区），`git fetch origin` 记录基线 SHA 与 `git status --short`；按验收链规范执行，实现方不得兼任裁决方。
3. **先写行为测试**：先在 `tests/api/test_job_applications_api.py` 加 never-delivered revive applied/interview 用例（及 store 级测试），在 base 上运行确认失败并记录行为级红（预期 base 200+application）。
4. **实现最小守卫**：在 `src/resualign/job_library/__init__.py` 的 `_resolve_job_update_lifecycle`/`update_job`（`:509-562`、`:2029-2033` 附近）于写库前判断 `revive` + 当前 `withdrawn` + 目标 `applied/interview` + 更新前无 `job_applications` 行 → 抛 `StatusTransitionError`（`UserStoreError` 子类）；确保不进入 `_persist_job_update`（不写 `library_jobs`/`application_snapshots`）。
5. **精确更新既有测试**：按 Q4 授权改写 `tests/api/test_pipeline_board.py:382-399` 场景（保留 `rejected_at` 语义），补 delivered revive 仍 200 的断言；不改其它断言。
6. **局部验证**：运行 §6 第 2 条受影响文件命令；检查 `git diff` 仅含 §4 Allowed paths；确认无 schema/迁移/OpenAPI/gate fixture diff。
7. **全量门禁 + 证据**：运行 §6 第 1、3、4、5 条；记录 `HEAD SHA`、`git status --short`、覆盖率数字、行为级红输出；保存实施记录到 `plans/b19-ra-issue226.md`。
8. **独立 Verifier + 人审签收**：全新 `verifier` 会话（不同模型优先）亲自重跑 §6 全部命令并核对证据；按四问分级留痕；owner 书面签收后方可合并/关闭 issue。若 Q5 批准清理，作为独立后续任务跟踪，不在本 PR 夹带。

---

## 10. Owner 决策问题（每题 ≥2 候选 + 推荐 + 理由；本节未答复前不得代答）

### Q1 语义口径：从未投递的 `withdrawn` 岗位显式 `revive` 到投递阶段时，是否视为「投递事实」？

- **候选 A（推荐）— 拒绝 revive**：never-delivered 的 withdrawn 岗位 revive 到 `applied`/`interview` 返回 422，不创建 application、不改变岗位状态；用户应先显式「记录投递」（`POST /api/jobs/{id}/application` 或在 `draft` 上走记录投递）或先 revive 到 `draft`。理由：同时满足 `plans/224` AC4「未投递岗位不得因 revive 凭空创建 application」、B5 AC3/AC4「放弃不凭空建投递、漏斗与看板同口径」与 ADR-0067 单一事实源；不产生「已投递岗位无事实源」悬空态。
- **候选 B — 允许岗位状态变更但不建 application（票面选项一原样）**：200，job 变 `applied/interview`，不写 `job_applications`（并需同时抑制 legacy `application_snapshots`）。理由：字面最贴「revive 不落事实源」；代价是 `GET application` 404 与看板 applied+ 岗位数/funnel applications 数不再一致（破坏 B5 AC4），需要新口径说明且后续漏斗结果回填/加 outcome 会 404。
- **候选 C — 视为用户声明投递（票面选项二）**：保留创建 application，并在 API/文案说明「revive 到已投递会补建投递事实」，同时补齐相邻漂移（revive→interview、delivered withdrawn/offer revive applied 的 application 状态对齐、snapshot 一致性）。理由：API 层 revive 是显式动作，可解释为用户确认「确实投递过」；代价是与 `plans/224` AC4 字面及 B5「不为放弃凭空造投递」冲突，需 owner 明确修订既往口径/ADR，且当前无 revive 前端 UI 需明确文案载体。
- **推荐：候选 A**；若产品认定 revive→applied 就是补记投递，则选候选 C（并出 v2 重写 AC/允许改 API 文案或 ADR 修订）；不建议 B。

### Q2 守卫放在哪一层（若 Q1=A）？

- **候选 A（推荐）— store 生命周期层**：`src/resualign/job_library/__init__.py` 的 `_resolve_job_update_lifecycle`/`update_job` 写库前检查更新前 `current` + `get_job_application`，抛 `StatusTransitionError`；router 现有 `UserStoreError → 422`（`jobs.py:836-839`）自动生效。理由：单文件改动、持久化前原子拦截（不产生 snapshot/字段副作用）、覆盖全部 `update_job` 调用入口，且不改纯 FSM 语义与 API schema。
- **候选 B — router 前置层**：`src/resualign/api/routers/jobs.py:823` 开头读取 job/application，发现 never-delivered revive→delivered 直接 422，再调用 `update_job`。理由：改动只在 API 层、测试只需 API 级；代价是 store 直调/未来入口可绕过，且 pre-read 与 `update_job` 之间有两个 DB 连接的时间窗（单用户下风险小），需允许改 `jobs.py`。
- **候选 C — application 写入前置信号**：给 `upsert_job_application`/`_sync_application_for_status` 增加 `allow_create`/来源参数或统一 never-delivered 守卫，router 在 revive 时传 `False`。理由：能作为纵深防御并统一 `interview` 路径；代价是接口签名/多处调用方改动，若设计不当会误伤合法 `POST /application` 与 `draft→applied` 记录投递，扩散大于候选 A。
- **推荐：候选 A**；候选 C 可在后续单独整理为 `_sync_application_for_status` 的统一防御，不作为本窄修必需。

### Q3 「已投递事实」用什么判定？

- **候选 A（推荐）— 仅 `job_applications` 行存在**：读取更新前 `get_job_application(tenant_id, job_id) is not None`（ADR-0067 `docs/adr/0067-job-application-spine.md:17-39` 单一事实源）。理由：与现有架构一致；`library_jobs.status/applied_at` 只是投影；`draft→withdrawn` 正常路径两者都空，命中 never-delivered；`withdrawn→revive draft` 不受影响。
- **候选 B — `job_applications` 存在 OR `library_jobs.applied_at` 非空**：把历史上手工写入 `applied_at` 但未落事实的行也视为曾投递，允许 revive→applied 并新建 application（会用今天或历史日期？需另定）。理由：对旧异常数据更宽容；代价是 `applied_at` 本身是投影/可经 PATCH 随 withdrawn 一并写入（实测 `draft→withdrawn + applied_at` 即可出现），会放行「无事实源但带日期」的 incomplete 状态，仍可能制造 application。
- **候选 C — 多字段历史组合（applied_at / final_draft_version / offer_at 等）**：理由：看似覆盖更多数据；代价是口径分散、易与迁移 49 回填逻辑漂移，不推荐。
- **推荐：候选 A**；若 owner 已知旧库中存在大量「有 applied_at 无 application」且希望宽容，可选 B 并明确补写 `applied_at` 取值规则（否则会重复出现 job/app 日期不一致）。

### Q4 本轮范围与既有测试改写授权？

- **候选 A（推荐）— 覆盖 revive→`applied` + `interview`，相邻另开票；授权精确改写一条既有测试**：本轮补两目标（同根因、同一 `withdrawn` 守卫）的 422 测试；明确授权仅精确改写 `tests/api/test_pipeline_board.py:382-399`（将准备步骤改为先记录投递再 withdrawn→revive interview，保留 200/`rejected_at` 断言）；相邻缺陷（非 revive withdrawn→applied 200 且建 application、delivered withdrawn/offer revive applied 的 application 状态不跟随、revive 写 legacy application_snapshots、bulk withdrawn→interview）另开票记录，不在本 PR 顺手改。理由：堵住同根因两面，范围仍窄；保留原测试意图（revive 保留 `rejected_at`）而非删除。
- **候选 B — 仅按票面字面覆盖 revive→`applied`**：范围最小，不需改 `test_patch_status_revive_from_withdrawn`（它走 interview）；但 revive→interview 仍会捏造 application，同一根因留下已知洞，且未来需要再次动同一守卫。
- **候选 C — 扩大本轮一并修复所有相邻路径**：把非 revive withdrawn→applied、delivered withdrawn/offer→applied 对齐、snapshot 抑制、bulk terminal guard 全部纳入；风险与涉及面显著扩大（router/upsert/sync/bulk/更多测试），需要新 AC 与 Allowed paths，不建议与本窄修合并。
- **推荐：候选 A**；若 owner 选 B，请明确接受 `revive→interview` 残余风险；若选 C，请授权在 v2 扩 Allowed paths 并重写 ADR/AC。

### Q5 已有捏造 application 脏数据是否需要清理路径？

- **候选 A（推荐）— 默认不清理、不迁移**：本轮只修未来写入；存量保留，修复记录如实说明无法自动识别（`job_applications` 无 origin 字段，迁移 49 只回填）；如用户遇到可手动处理/人工核对。理由：无法确定性区分捏造行与合法 unbound/历史投递，任何自动删除都会破坏事实源与真实性；符合「禁止迁移/批量改写历史数据」既有约束。
- **候选 B — 另开只读盘点任务**：由 owner 授权后提供只读 SQL/脚本（不改数据）统计可疑行（如 job 当前 active + `rejected_at` 非空 + app `created_at` ≥ `rejected_at` 日期），人工逐条确认后再单独处置；本轮不执行。理由：可量化风险，但不自作主张改数据；需 owner 明确是否立项。
- **候选 C — 一次性迁移/脚本清理（删除或降级）**：需要新迁移或运维脚本、备份、判定规则与人工签收，且存在误删真实投递的风险。理由：issue 未要求清理，且当前无可靠 provenance，不推荐。
- **推荐：候选 A**（如 owner 认为存量必须处置，选 B 并另立任务，不在本票实现内）。

---

## 11. 修订记录

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v1 草案 | 2026-12-16 | 只读勘察 worker 初稿（基线 `822aba71a4246001052e5892a2d4b9f2a121f53c`）：复现路径、同根因/相邻实测、测试基线（1525 passed / 7 skipped）、Allowed paths、AC、验证命令、Q1–Q5 待 owner 裁决。未冻结、未实现、未提交。 |
| v1.0 冻结 | 2026-12-16 | owner 裁决 Q1–Q5 全取推荐（A/A/A/A/A，item 218 事件 e3484）；状态行改已冻结；实现方开工，先单独提交冻结契约再实现 | owner 书面答复 item 218 |

---

## 12. 实施记录（2026-12-16，issue #226）

- 开工基线：`origin/main` = `822aba71a4246001052e5892a2d4b9f2a121f53c`（`git fetch origin` 后未前进）。
- owner 裁决：item 218 事件 e3484，Q1=A、Q2=A、Q3=A、Q4=A、Q5=A（全取推荐）。
- 提交：
  - `ccf04ca` `docs(b19-ra): 冻结 issue #226 修复契约 v1.0（Q1–Q5 owner 裁决全取推荐）`
  - `673e249` `fix(jobs): 拒绝从未投递的放弃岗位 revive 到已投递/面试中（#226）`
- 分支：`shing26/b19-ra226-recon`；变更均在 §4 Allowed paths。

### 12.1 实现摘要

- `src/resualign/job_library/__init__.py` `_resolve_job_update_lifecycle`（`:524-538`）：在 `current` 读取之后、任何持久化之前，若 `revive=True`、当前 canonical 状态 `withdrawn`、目标 canonical 状态 ∈ `{applied, interview}`，且 `store.get_job_application(tenant_id, job_id) is None` → 抛 `StatusTransitionError("从未投递的岗位不能重新打开为已投递/面试中；请使用记录投递或先重新打开为草稿")`。`update_job` 不进入 `_persist_job_update`（不改 `library_jobs`/不写 legacy `application_snapshots`），router `jobs.py:836-839` 现有 `UserStoreError → 422` 自动生效。
- Q3=A：投递事实仅以更新前 `job_applications` 行存在为准；Q2=A：守卫位于 store 生命周期层，不依赖路由；未改 `upsert_job_application` 签名、`applied_at` 口径。
- `tests/api/test_job_applications_api.py`：新增 `test_revive_never_delivered_withdrawn_to_applied_is_rejected`、`test_revive_never_delivered_withdrawn_to_interview_is_rejected`（含已存定稿时无 legacy snapshot 断言）、`test_revive_delivered_withdrawn_keeps_existing_application[applied/interview]`。
- `tests/storage/test_job_applications.py`：新增 `test_revive_never_delivered_withdrawn_is_rejected_at_store[applied/interview]`、`test_revive_delivered_withdrawn_is_allowed_at_store[applied/interview]`。
- `tests/api/test_pipeline_board.py:382-399`：按 Q4=A 授权精确改写 `test_patch_status_revive_from_withdrawn` 准备步骤（先 `POST /application` 记录投递，再 withdrawn → revive interview），`200` 与 `rejected_at == "2026-08-12"` 断言原样保留；同文件其它 revive 断言未改。
- Q5=A：未做任何历史数据清理/迁移/改 schema；存量捏造行无法自动识别（`job_applications` 无 origin 字段），保留并按修复说明如实披露。

### 12.2 AC 对照

| AC | 结果与证据 |
| --- | --- |
| AC1 行为级红 | 守卫实现前（仅加入新测试）运行：`test_revive_never_delivered_withdrawn_to_applied_is_rejected`、`..._to_interview_is_rejected`、store 守卫 2 参数用例 → **4 failed, 1 passed**（`test_patch_status_revive_from_withdrawn` 因已改为先记录投递而通过）；API 侧失败为返回 200/创建 application，store 侧为 `DID NOT RAISE StatusTransitionError`。 |
| AC2 拒绝语义 | API 两用例断言 422、`detail` 含「从未投递」「不能重新打开」、岗位保持 `withdrawn`、`applied_at` 为空、`rejected_at` 保留；错误体 JSON（router 现有 422 契约）。 |
| AC3 无副作用 | API 断言 `GET /application` 404、funnel applications 0；interview 用例先保存定稿再 revive，断言 `list_application_snapshots("local", job_id) == []`；store 用例断言无 job_applications/无 snapshot。 |
| AC4 合法路径不回归 | 新增 delivered withdrawn→applied/interview 用例（200、application 唯一、funnel 1）；#224 `rejected→applied` 与 rejected 终态 guard、`draft→applied/interview/offer`、`POST /application` 既有用例全部通过。 |
| AC5 事实判定 | 守卫读 `store.get_job_application(...) is None`，位于 `_resolve_job_update_lifecycle` 写库前；仅 `applied_at` 非空不放开创建。 |
| AC6 既有测试精确更新 | `tests/api/test_pipeline_board.py:382-399` 仅新增记录投递准备步骤，原 200/`rejected_at` 断言保留；其余测试未删弱。 |
| AC7 Store 级覆盖 | `tests/storage/test_job_applications.py` 2 个 None 守卫参数用例 + 2 个已投递允许参数用例通过。 |
| AC8 门禁 | 见 12.3；`git diff origin/main...HEAD -- contracts tests/fixtures/gate` 为空（OpenAPI 快照与 gate fixture 无 diff）。 |
| AC9 范围与数据 | `git diff --name-only origin/main...HEAD` 仅 `plans/b19-ra-issue226.md`、`src/resualign/job_library/__init__.py`、`tests/api/test_job_applications_api.py`、`tests/api/test_pipeline_board.py`、`tests/storage/test_job_applications.py`；无 schema/迁移/数据清理。 |

### 12.3 验证命令与实测结果（实现 commit `673e249` + 本文档记录前工作树）

| 命令 | 结果 |
| --- | --- |
| `PYTHONPATH=src python -m pytest tests/ -q` | **1533 passed, 7 skipped in 571.73s**（exit 0） |
| `PYTHONPATH=src python -m pytest tests/api/test_job_applications_api.py tests/api/test_pipeline_board.py tests/storage/test_job_applications.py tests/storage/test_status_lifecycle.py tests/contracts/test_contract.py -q` | **77 passed in 65.17s**（exit 0） |
| `PYTHONPATH=src python -m pytest -n auto --cov=resualign --cov-report=term-missing --cov-fail-under=85 tests/` | **1533 passed, 7 skipped in 197.54s；Total coverage 89.38%**（exit 0） |
| `python -m ruff check src/ tests/ benchmarks/ run.py` | **All checks passed!**（exit 0） |
| `PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check` | **分层棘轮通过（违规 0 项，循环 0 项，api_module._ 站点 0 处）**（exit 0） |
| `npm install --prefix tests/frontend --no-audit --no-fund` + `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | **747 passed, 0 failed** |
| `node tests/frontend/imports-check.mjs` | **import graph OK** |

### 12.4 相邻缺陷另开票清单（Q4=A，不在本 PR 修复）

1. 非 revive 的 `withdrawn → applied` PATCH（`revive=false`）命中 append-only 分支（`__init__.py:538-549`）返回 200、岗位仍 withdrawn，但 router 仍走 `upsert_job_application` 创建 application。
2. 已投递岗位 `withdrawn`/`offer` 后 revive 到 `applied`，application 状态不跟随（只对齐 #224 的 `rejected`）。
3. revive/记录投递到 `applied` 时，已有定稿会写 legacy `application_snapshots`（Q4 决定不在本 PR 处理）。
4. `/api/kanban/bulk-status` 对 `withdrawn` 无终态 guard，批量 `withdrawn → interview` 可能经 `_sync_application_for_status` 创建 application。
