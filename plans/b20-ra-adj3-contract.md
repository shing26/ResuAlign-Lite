# B20-C ADR 决策 4 文档收口契约（v1.0，已冻结）

- 日期：2026-12-16
- 状态：已冻结（owner 裁决事件 e3617，item 219）
- 基线：origin/main = 5fab8cd57c26db91b0ca826156990083040ef082
- 来源：B20-C ADR 冲突裁决材料 `plans/b20-c-adr-decision-material.md`（工作区 barracuda）

## 1. 背景与裁决
ADR-0067 决策 4 原文写「旧 `applications` / `application_snapshots` 冻结：不再写新数据」。现状中 `application_snapshots` 仍由 PATCH/bulk 的若干路径写入，前端抽屉与 `GET /api/jobs/{job_id}/snapshots` 仍在读，既有用例正向锁定写入行为。owner 裁决采用 C1：维持现状，仅修订 ADR-0067 决策 4 口径，零代码/零测试/零 UX 回归。

## 2. 决策 4 冻结核对事实
- `job_applications` 是投递事实源；`library_jobs.status/applied_at` 是投影（ADR-0067 决策 1–2 不变）。
- 主入口 `POST /api/jobs/{id}/application` 本就不写 `application_snapshots`。
- 现役写入点：PATCH revive→applied、PATCH 非 revive append-only applied、bulk draft→applied / append-only applied 仍写快照（B20-A/D/B 未改变这些行为）。
- 快照读取面仅 `GET /api/jobs/{job_id}/snapshots` 与前端抽屉；timeline/funnel/dashboard/review 不读快照。
- 正向断言锁定写入行为（如 `tests/api/test_local_ingest_snapshots.py:343-345,375-378`、`tests/api/test_kanban_transitions.py:595` len==2、e2e `test_local_ingest_v4_smoke.py:71-77,105-120`）。

## 3. 交付物
1. 新增 `plans/b20-ra-adj3-contract.md`：本契约原文（冻结 v1.0）。
2. 修改 `docs/adr/0067-job-application-spine.md`：
   - 原决策 1–5 不删、不重编号、不弱化；
   - 决策 4 改为限定口径：「旧 `applications` / `application_snapshots` 作为投递事实源层冻结：不再把它们作为投递事实源写入新投递事实；`application_snapshots` 继续作为只读历史/展示投影由既有 PATCH/bulk 路径写入，供桌面抽屉与 `GET /snapshots` 读取，直至前端切换完成；迁移 49 只从 `library_jobs.applied_at` 回填 `job_applications`。」
   - 追加修订记录条目，注明 owner 裁决来源（item 219 / B20-C C1），不改变 ADR 状态「已采纳」。
3. 开 PR 到 main。worker 不得自行 merge/push main。

## 4. 验收标准（可执行命令）
在 PR 分支 worktree 执行并记录输出：
- `git diff --name-only origin/main...HEAD` 输出只包含 `plans/b20-ra-adj3-contract.md` 与 `docs/adr/0067-job-application-spine.md`；
- `git diff --check` 无输出（退出码 0）；
- `git status --short` 干净（提交后无未跟踪/未提交文件，忽略已 gitignore 的运行产物除外）；
- `git diff -- docs/adr/0067-job-application-spine.md` 逐行确认：原决策 1–5 未删、未重编号、未弱化；决策 4 的修订采用「限定口径 + 修订记录」，不是 supersede/废弃；
- 不执行、不改动任何测试断言；不跑测试也属于本票允许范围（docs-only）。若仓库 CI 强制跑测试，可只读执行，但不得以任何方式改测试换绿。

## 5. 边界与 Forbidden（硬约束）
- 不修改产品代码、测试、前端、schema、OpenAPI、迁移或任何数据；
- 不修改 ADR-0028 / 0033 / 0044 / 0047 / CONTEXT.md；
- 不改变 `application_snapshots` 任何写入/读取路径；不清理 `append_application_snapshot` / `get_application_snapshot` 死方法；
- 不改 `POST /api/jobs/{id}/application` 不写快照的现状；
- 不声明 A/D/B 行为有任何变化；快照行为仅由 C 票文档口径变更；
- 不做存量回填/盘点/清理，不开兜底票；
- 不授权改写、删除、弱化任何既有断言；
- 不把任何 key/token/口令写入代码、文档、PR 描述或证据；
- 仅使用已授权聚合模型（如 `opencode-go/deepseek-v4.1-flash[1m]`），禁用官网 DeepSeek v4-pro（`deepseek/` provider、官方 API）及官网 API key；
- worker 不自行合并、不 push main；合并在 owner 书面签收后由协调方以 merge commit 执行。

## 6. 人审四问（PR 描述中给出）
1) 改了什么：仅冻结契约文件 + ADR-0067 决策 4 限定口径修订；
2) 为什么：消除 ADR-0067「不再写新数据」字面与现役快照抽屉/测试之间的冲突，不动行为；
3) 影响谁：只影响文档口径，代码/测试/API/前端/数据零影响；
4) 怎么退：revert 两个 commit 即可，无迁移/数据回滚。
