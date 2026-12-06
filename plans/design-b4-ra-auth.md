# 契约 — ResuAlign 认证模式下驾驶舱/复盘静默空白（P1，冻结 v1.0）

## 基线
仓库 shing26/ResuAlign-Lite，base main `498ee6a8d00d4bad4e061b2e7dca99da56c0dc50`（2026-12-06）。

审计事实：
- `src/resualign/static/app/dashboard-view.js:73-84` 三个 `fetch`（/api/dashboard、/api/jobs、/api/master-resumes）无 Authorization；失败时 `payload` 保持 `defaults`（`:61-71`），页面无错误态。
- `src/resualign/static/app/review-view.js:197-202`（两处裸 fetch）、`:305-312`（标注 PATCH 裸 fetch）。
- `src/resualign/static/app/events.js:237-291` 的 `api()` 会带 Bearer 并在 401 弹登录框（正确范式）。
- `docs/deployment-security.md:33-34` 将 `PERSONAL_MODE=0` 列为受支持部署；`main.js:4246-4259` 只有登录、没有注册/登出。

## Allowed paths
- `src/resualign/static/app/dashboard-view.js`
- `src/resualign/static/app/review-view.js`
- `src/resualign/static/app/events.js`（仅当需要导出/复用 `api()`）
- `src/resualign/static/app/main.js`（仅当需要补登出入口/登录态切换）
- `tests/frontend/**` 下新增/扩展测试文件
- `plans/design-b4-ra-auth.md`（契约原样 + 实施记录）

## Acceptance criteria
- **AC1 统一鉴权**：认证模式下 dashboard 与 review 的所有请求（含标注 PATCH）都走带 Bearer 的 `api()`；不得再出现裸 `fetch` 调受保护接口。
- **AC2 错误可见**：401/无 token 时，驾驶舱显示「未登录/无权限」这类明确错误态并引导登录，不得以全 0 默认值冒充「没数据」；复盘页不得只显示「暂不可用」而无登录入口。
- **AC3 登录态体验**：登录成功后相关页面能重新加载出真实数据；提供登出入口（若 main.js 已有登录框，允许在同一处补登出）；默认匿名模式（PERSONAL_MODE=1）行为不变。
- **AC4 测试**：新增/扩展行为测试：无 token 请求 401 → 驾驶舱显示错误/登录而非全 0；有 token → 请求带 `Authorization: Bearer` 且渲染数据。旧实现上第一条必须红。
- **AC5 门禁全绿**：
  ```
  npm install --prefix tests/frontend --no-audit --no-fund
  node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
  node tests/frontend/imports-check.mjs
  for f in src/resualign/static/app/*.js; do node --input-type=module --check < "$f"; done
  ```
- **AC6 范围**：不改后端/接口；默认匿名模式不变；diff 只允许上述文件。

## Forbidden
- 改后端鉴权；把 401 当空数据；改既有断言换绿；新增依赖；合并、关闭 PR。

---

# 实施记录

## 分支与基线
- 独立 worktree：`D:\orca\workspaces\ResuAlign-Lite\b4-ra-auth`
- 分支：`shing26/b4-ra-auth`
- 起点 / 冻结 base：`498ee6a8d00d4bad4e061b2e7dca99da56c0dc50`
- 实施前 `git status --short` 为空。

## 改动文件（全部在 Allowed paths 内）
1. `src/resualign/static/app/dashboard-view.js`
   - 三个裸 `fetch`（`/api/dashboard`、`/api/jobs?limit=500`、
     `/api/master-resumes`）改为 `api()`：自动带 `Authorization: Bearer`，
     401 走统一登录引导（AC1）。
   - 任一请求失败不再退回 `defaults` 渲染全 0 KPI；新增
     `renderDashboardError()`：401 → `[data-dashboard-auth-error]`
     「未登录或无权限」+ 登录按钮；其它错误 → `[data-dashboard-load-error]`
     + 重试（AC2）。
2. `src/resualign/static/app/review-view.js`
   - `/api/review`、`/api/jobs?limit=500` 与标注 `PATCH /api/jobs/{id}`
     全部改走 `api()`（AC1）。
   - 401 不再显示无出口的「聚合数据暂不可用」；新增 `reviewErrorHtml()`：
     401 → `[data-review-auth-error]` + 登录入口，其它错误 → 重试（AC2）。
3. `src/resualign/static/app/events.js`
   - 仅补 `api()` 错误契约：401 提前抛出时给 `error.status = 401`，让视图
     能把鉴权失败与普通加载失败区分开（不改鉴权逻辑）。
4. `src/resualign/static/app/main.js`
   - `boot()` 的登录态判定改为「`/api/auth/me` 成功 ∧ 无 token」才是个人
     模式（`state.personal = !state.token`）；认证模式下有 token 时后续 401
     仍会弹登录框。
   - 新增顶栏认证控件（`index.html` 不在本票范围，故由 JS 注入
     `.topbar-actions__right`）：有 token 显示账号 + 登出；无 token 且认证
     模式显示登录；个人模式不渲染任何控件（AC3）。
   - 新增 `open-login` / `logout` 动作；登录成功保存 `body.user` 并刷新
     控件后 `render()`，当前页随即重新拉取真实数据（AC3）。
5. `tests/frontend/dom/dashboard-review-auth.test.mjs`（新增）
   - 5 条行为级用例：驾驶舱 401 鉴权态（非全 0）、带 token 的三个请求均带
     Bearer 且渲染真实数据、非鉴权 500 显示重试、复盘 401 登录入口、
     复盘标注 PATCH 带 Bearer。
6. `plans/design-b4-ra-auth.md`（本文件：契约原样 + 实施记录）。

## 门禁输出（本地）
```
$ npm install --prefix tests/frontend --no-audit --no-fund
up to date in 2s

$ node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
ℹ tests 709
ℹ pass 709
ℹ fail 0

$ node tests/frontend/imports-check.mjs
import graph OK

$ for f in src/resualign/static/app/*.js; do node --input-type=module --check < "$f"; done
ALL_APP_MODULES_SYNTAX_OK
```
额外回归：`PYTHONPATH=src python -m pytest tests/api/test_personal_mode.py -q`
→ 6 passed（个人模式/匿名入口契约未变）。

## 旧实现必红证据（AC4）
在 base `498ee6a` 的临时 detached worktree 中安装同样的前端依赖，只复制
新增测试文件后运行：
```
$ node --test tests/frontend/dom/dashboard-review-auth.test.mjs
✖ dashboard shows a login error state on 401 instead of zero KPIs
✖ dashboard sends Bearer on every protected request and renders data
✖ dashboard distinguishes a non-auth load failure from empty data
✖ review shows a login entry on 401 instead of a dead-end message
✖ review annotation PATCH carries the Bearer token
ℹ tests 5 / pass 0 / fail 5
```
失败点分别是：401 未渲染鉴权错误态、`/api/dashboard` 未带 Bearer、
500 仍渲染默认数据、复盘 401 无登录入口、标注 PATCH 未带 Bearer。
同一文件在本分支上 5/5 通过。

## 范围与边界
- 未改后端、路由或接口；`PERSONAL_MODE=1` 匿名路径保持原行为（个人模式
  不渲染认证控件，请求不带 token）。
- 未改任何既有断言；未新增依赖；未合并、未关闭 PR。
- 本文证据为实施方本地输出，合并前仍需 Verifier 在冻结 HEAD 上独立重跑。

---

## 独立验收（Verifier）

- 验收方：全新独立 Orca worker 会话 `orca_session_id:8a69fceb-3ad1-42cd-af35-eac76652257c`
  （task `task_9ee67c28252c`），只读执行；未实现、未改文件、未装依赖、
  未 commit/push/merge/close PR。
- 验收时间：2026-12-07；冻结 HEAD：`9107fbf337baa6062af19807750acbaed3f65742`。
- 说明：以下为 Verifier 返回的原始证据包，原文追加、未改动。Orca 投影显示
  该独立会话实际 provider 为 `trae-cn/deepseek-v4.1-flash[1m]`（原计划的
  `claude-fable-5-2` 未生效），故独立性成立但未跨模型。

### 证据包原文

# 验收证据包 — PR #219（B4 认证模式驾驶舱/复盘静默空白）

**验收方**：独立 Verifier（未实现、未改文件、未装依赖、未 commit/push/merge/close PR）
**仓库**：shing26/ResuAlign-Lite
**候选 worktree**：`D:\orca\workspaces\ResuAlign-Lite\b4-ra-auth`
**冻结契约**：`plans/design-b4-ra-auth.md` 顶部「契约」节（AC1–AC6 + Allowed paths + Forbidden）

## 0. 绑定与基线核对（全部由 Verifier 亲自重跑）

| 项 | 命令 | 退出码 | 关键输出 |
|---|---|---|---|
| 候选 HEAD | `git rev-parse HEAD` | 0 | `9107fbf337baa6062af19807750acbaed3f65742` ✔ 与冻结 HEAD 一致 |
| 候选分支 | `git branch --show-current` | 0 | `shing26/b4-ra-auth` |
| 候选工作区 | `git status --short` | 0 | 空（无未提交/未跟踪改动） |
| 冻结 base | `git rev-parse 498ee6a8…` | 0 | `498ee6a8d00d4bad4e061b2e7dca99da56c0dc50` ✔ |
| 对照 worktree HEAD | `git rev-parse HEAD`（b4-verify-base） | 0 | `498ee6a…`（detached at base） |
| 对照 `static/app` 与 base 一致 | `git diff --stat 498ee6a -- src/resualign/static/app` | 0 | 空输出 ✔ |
| 新测试文件一致 | `cmp` 候选 ↔ 对照 | 0 | 无差异 ✔ |
| 对照依赖 | 检查 node_modules / happy-dom | 0 | 均存在，未执行 npm install ✔ |

**HEAD + `git status --short` 绑定成立**：证据对应 `9107fbf…` 且工作区干净，无「验证后又被改」的缺口。

## 1. 路径合规（AC6）

`git diff --name-status 498ee6a..HEAD` 共 6 个文件，逐条比对 Allowed paths：

| 状态 | 文件 | 是否在 Allowed paths |
|---|---|---|
| A | `plans/design-b4-ra-auth.md` | ✔ |
| M | `src/resualign/static/app/dashboard-view.js` | ✔ |
| M | `src/resualign/static/app/events.js` | ✔ |
| M | `src/resualign/static/app/main.js` | ✔ |
| M | `src/resualign/static/app/review-view.js` | ✔ |
| A | `tests/frontend/dom/dashboard-review-auth.test.mjs` | ✔（`tests/frontend/**`） |

无后端/路由/`index.html`/`styles.css`/`package.json`/依赖清单改动；未改既有断言（只新增测试文件）。**路径合规 PASS。**

## 2. AC5 门禁（Verifier 亲自重跑，非采信实施记录）

| 命令 | 退出码 | 关键输出 |
|---|---|---|
| `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | 0 | `ℹ tests 709 / pass 709 / fail 0`（17/18 次运行如此） |
| `node tests/frontend/imports-check.mjs` | 0 | `import graph OK` |
| 逐文件 `node --input-type=module --check`（17 个 `static/app/*.js`） | fail=0 | 17 个模块语法全过 |
| happy-dom 存在性 | 0 | 已存在，未安装 |

**环境噪声说明（如实上报，非断言失败）**：18 次全量运行中有 1 次出现 `FATAL ERROR: JavaScript heap out of memory` 与 11 次 Windows `spawn UNKNOWN (errno -4094)`，计数 `tests 548 / pass 529 / fail 19`，**无任何 `ERR_ASSERTION`**；受影响文件单独重跑 11/11 pass，其余 17 次（含连续 12 次）稳定 709/709 exit 0；base 对照稳定 704 pass/5 fail。判定为环境级抖动，非实现缺陷。**AC5 PASS。**

## 3. AC4 双向证据（Verifier 亲自重跑）

| 环境 | 命令 | 退出码 | 结果 |
|---|---|---|---|
| 候选 `9107fbf` | `node --test tests/frontend/dom/dashboard-review-auth.test.mjs` | 0 | **5/5 pass** |
| base `498ee6a` | 同上（同文件，对照 worktree） | 1 | **5/5 fail** |

base 失败断言（必红，逐条对应契约 AC4 要求）：401 未渲染驾驶舱鉴权错误态、`/api/dashboard` 未带 Bearer、500 仍渲染默认数据、复盘 401 无登录入口、标注 PATCH 未带 Bearer。**双向证据成立，AC4 PASS。**

## 4. AC1 / AC2 / AC3 代码级核对（只读）

**AC1 统一鉴权**：`dashboard-view.js` 三处、`review-view.js` 两处 GET + 标注 `PATCH /api/jobs/{id}` 全部改走 `api()`（自动带 `Authorization: Bearer`）；两文件内已无裸 `fetch` 调受保护接口。PASS。

**AC2 错误可见**：401 时驾驶舱渲染 `[data-dashboard-auth-error]`「未登录或无权限」+ `data-action="open-login"`，不再退回全 0 KPI；复盘渲染 `[data-review-auth-error]` + 登录入口，不再只剩「暂不可用」；非鉴权失败走 `[data-dashboard-load-error]`/`[data-review-load-error]` + 重试；`payload` 为 null 也走错误态。PASS。

**AC3 登录态体验**：`main.js` 补 `open-login`/`logout` 动作、`syncAuthControls()` 注入 `.topbar-actions__right`（有 token 显示账号+登出，认证模式无 token 显示登录，个人模式隐藏）；登录成功保存 `body.user` 后 `render()` 重拉真实数据；后端端点存在（`auth.py:70` POST logout、`:78` GET me）；`boot()` 中 `state.personal = !state.token` 保证 `PERSONAL_MODE=1` 匿名路径不变。PASS。

**后端回归**：`PYTHONPATH=src python -m pytest tests/api/test_personal_mode.py -q` → 退出码 0，**6 passed**（个人/匿名入口契约未变）。PASS。

## 5. CI 与 PR 状态

- `gh pr checks 219`：退出码 0，**12 项全部 pass**（Stage 1–6 × 2 个 run），0 fail，0 pending。
- `gh pr view 219`：`headRefOid=9107fbf…`（与冻结 HEAD 一致）、`isDraft=false`、`reviews=0`、`comments=0`。

**⚠ 过程事实（如实上报，非本 Verifier 行为）**：任务前提写「PR #219 OPEN，勿合并/关闭」，但实查 `state=MERGED`，`mergedAt=2026-12-06T16:31:19Z`，`mergeCommit=6abfdc29571819f33a9bfb17de841f5ae5b55201`，合并人为仓库所有者 `shing26 (CCShing)`。经核验：`origin/main` 已含 `9107fbf`，merge commit 内容与冻结 HEAD 完全一致（`git diff --stat 9107fbf 6abfdc2` 为空）；本地 `main` 陈旧（`7698899`）未含合并。该合并发生在本次验收会话之前、由所有者完成，**不改变 AC1–AC6 的技术证据**，但「OPEN」前提已不成立，需协调者知悉。

## 6. AC 覆盖表

| AC | 内容 | 证据来源 | 结论 |
|---|---|---|---|
| AC1 | 统一鉴权（含 PATCH） | 代码核对：全部走 `api()`，无裸 fetch；测试 2/5 与 5/5 验 Bearer | PASS |
| AC2 | 错误可见（401 明确态+登录入口） | 代码核对 + 测试 1/3/4 | PASS |
| AC3 | 登录态体验 + 匿名不变 | 代码核对 + pytest 6 passed | PASS |
| AC4 | 双向测试证据 | 候选 5/5 pass；base 5/5 fail | PASS |
| AC5 | 门禁全绿 | 709/709、import graph OK、17 模块语法 OK（1 次环境 OOM 已甄别） | PASS |
| AC6 | 范围合规 | 6 文件全部在 Allowed paths，无越界 | PASS |

## 结论

**PASS**

全部验收命令由 Verifier 在冻结 HEAD `9107fbf337baa6062af19807750acbaed3f65742` 上独立重跑，退出码 0，AC1–AC6 均有证据覆盖；base 对照 5/5 必红，路径无越界。唯一需上报的是 PR #219 已由所有者于 2026-12-06T16:31:19Z 合并（内容等同冻结 HEAD），与任务「OPEN」前提不符，非本次验收行为。

