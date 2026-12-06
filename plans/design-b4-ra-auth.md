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

