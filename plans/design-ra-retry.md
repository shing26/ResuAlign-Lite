# 契约 — ResuAlign 分析失败无重试入口（P1，冻结 v1.0）

## 基线
仓库 shing26/ResuAlign-Lite，base = main `c6d364f`（2026-12-06 核实）。
事实：
- `src/resualign/static/app/format.js:781` 渲染 `<button ... data-action="retry-gap-stage">重试差距分析</button>`。
- `src/resualign/static/app/main.js` 的 actions 分发表（约 `:2711` 有 `"analyze-jd"`）**没有** `retry-gap-stage` 处理器 → 点击无反应。
- `src/resualign/static/app/split-canvas.js:1093` `autoAnalyzeJd`：`jd.status === "failed"` 直接 return，不再重试；`:1130` 注释所称的手动「解析 JD」按钮并不存在。
- 后端支持重跑：`POST /api/workbench/session/{session_id}/analyze`（`split-canvas.js:1107` 已在用）。
- 门禁：`node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs`、`node tests/frontend/imports-check.mjs`、逐文件 `node --input-type=module --check`。

## Allowed paths
- `src/resualign/static/app/main.js`
- `src/resualign/static/app/split-canvas.js`
- `src/resualign/static/app/format.js`（只有渲染失败态入口需要时）
- `tests/frontend/format.test.mjs` 或 `tests/frontend/` 下新增测试文件
- `plans/design-ra-retry.md`（契约原样 + 实施记录）

## Acceptance criteria
- **AC1 差距分析重试可用**：`data-action="retry-gap-stage"` 有处理器；点击后真的重跑该 session 的差距分析（复用 `POST /api/workbench/session/{id}/analyze` 或同等既有接口），成功后失败横幅消失、状态更新。
- **AC2 JD 失败可恢复**：JD 分析失败态有可点击的重试入口（复用 `analyze-jd` 处理器或等价路径），不再只能删岗位重建；`autoAnalyzeJd` 对 failed 的行为与手动入口一致。
- **AC3 不重复触发**：进行中（queued/running）时按钮禁用或重复点击被忽略，避免并发分析。
- **AC4 测试**：新增/扩展 `tests/frontend` 测试——断言 actions 分发表含 `retry-gap-stage` 且调用到分析入口、进行中不重复触发；旧实现（无处理器）必须红。
- **AC5 门禁全绿**：
  ```
  npm install --prefix tests/frontend --no-audit --no-fund
  node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
  node tests/frontend/imports-check.mjs
  for f in src/resualign/static/app/*.js; do node --input-type=module --check < "$f"; done
  ```
- **AC6 范围**：diff 只允许上述文件；不改后端、不改接口契约、不动既有测试断言。

## Forbidden
- 改后端路由/服务；改既有断言；新增依赖；合并、关闭 PR。

---

# 实施记录

- **基线**：`origin/main` `c6d364f`（2026-12-06 fetch 后核实；本地 worktree
  `ra-retry` 原指向旧 `076c8b6`，已重建为基于 `c6d364f` 的
  `shing26/ra-retry`）。实施前 `git status --short` 为空。
- **改动文件**：
  - `src/resualign/static/app/format.js`：新增纯函数 `jdNoticeHtml(jd)`，
    在 JD 画像失败（`status === "failed"` 且无 profile）时渲染失败原因 +
    `data-action="analyze-jd"` 的「重试 JD 分析」按钮；复用既有
    `gap-notice` 样式与 `llmFailureNotice` 码表。
  - `src/resualign/static/app/split-canvas.js`：
    - 新增 `workbenchAnalysisRetryBlocked(session)`：`pending`
      （JD/差距任一 queued/running）、`complete`（画像与缺口报告都在）、
      `no-session`、`null`（可重试）四态。
    - 新增 `retryWorkbenchAnalysis(session, options)`：统一走
      `POST /api/workbench/session/{id}/analyze`，成功后把 jd/gap 置
      `queued` 并清空 error/code，再重渲染让失败横幅消失；模块级
      `analysisRetryInFlight` 在首个 await 之前上闸，挡住同帧连点。
    - `analyzeActiveJd` 改为委托同一入口，并在进行中/已完成时返回
      `{started:false, reason}`，供 `analyze-jd` 处理器给出准确 toast。
    - `autoAnalyzeJd` 改为调用 `retryWorkbenchAnalysis`，与手动入口共用
      接口与状态回写；`failed` 仍不自动重跑（避免刷新页面反复付费），
      失败恢复唯一入口是 JD 提示里的手动重试。
    - 右侧「岗位职责萃取」渲染 `jdNoticeHtml(jd)`。
  - `src/resualign/static/app/main.js`：actions 分发表新增
    `"retry-gap-stage"` 处理器（此前只有按钮、无处理器），并把
    `"analyze-jd"` 接上按钮参数与 no-op 结果提示。
  - `tests/frontend/ra-retry.test.mjs`（新增，11 条）：actions 分发表
    含 `retry-gap-stage` 且调用分析入口；失败态重试 POST 正确端点并回写
    queued；queued/running 与同帧第二次点击都不发请求；已完成不重跑；
    JD 失败入口存在；`autoAnalyzeJd` 与手动入口共用路径。
  - `plans/design-ra-retry.md`：契约原样 + 本记录。

- **旧实现为什么红**：在 `c6d364f` 的 app 源码上跑同一份新测试，模块导入即
  失败（旧 `format.js` 没有 `jdNoticeHtml`、旧 `split-canvas.js` 没有
  `retryWorkbenchAnalysis`）；单独检查旧 `main.js` 也确认 actions 分发表
  无 `"retry-gap-stage"` 字符串——正是「按钮点了没反应」的根因。

- **门禁结果（实施后，工作区状态见下）**：
  - `npm install --prefix tests/frontend --no-audit --no-fund` → added 4 packages
  - `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs`
    → **696 passed / 0 failed**
  - `node tests/frontend/imports-check.mjs` → `import graph OK`
  - 逐文件 `node --input-type=module --check` → 全部通过

- **范围核对**：`git diff --name-only c6d364f...HEAD` 仅含契约 Allowed
  paths 内文件；未改后端/接口/既有断言，无新增依赖，未合并或关闭 PR。

## 整改轮（2026-12-06，AC4 行为级证据）

Verifier 判定：PASS，但 D1 —— 原 AC4 的「旧实现红」是**导入级**
（新导出缺失导致链接期 SyntaxError，0 条测试体执行），不构成运行时行为
证据。本轮只补运行时测试，不改既有测试与源码断言。

- **新增文件**：`tests/frontend/dom/retry-gap-stage.test.mjs`（3 条用例）。
  用 happy-dom 引导真实 `main.js`（真实 actions 分发器 + 真实按钮），
  `fetch` 桩覆盖 auth/jobs/session/resumes/analyze，断言：
  1. `retry-gap-stage` 点击 → 恰好 1 次
     `POST /api/workbench/session/j1/analyze`，失败横幅消失、状态回 queued；
  2. 在途（POST 未返回）时按钮 `disabled`，且绕过 disabled 再分发 click
     不产生第二次 POST；
  3. JD 失败入口 `analyze-jd` 点击 → 一次 `POST .../j2/analyze`。
- **旧实现行为级红原始输出**（临时把 `c6d364f` 的 `main.js` /
  `split-canvas.js` 覆盖进 worktree，跑完 `git checkout --` 恢复，
  `git status --short` 无源码改动）：

  ```
  ✖ retry-gap-stage click dispatches exactly one analyze POST (4025.5375ms)
    Error: timeout waiting for first analyze POST
  ✖ a second click while the analyze request is in flight is ignored (4029.8782ms)
    Error: timeout waiting for first analyze POST for j3
  ✖ JD failure retry entry dispatches one analyze POST (4015.3852ms)
    Error: timeout waiting for [data-jd-notice] [data-action="analyze-jd"] on j2
  ℹ tests 3
  ℹ pass 0
  ℹ fail 3
  ```

  红的原因是点击后没有任何 POST（无 `retry-gap-stage` 处理器）/无 JD 失败
  入口，而非导入或语法错误；base 上按钮本身仍由旧 `format.js` 正常渲染。

- **新实现全绿原始输出**：

  ```
  ✔ retry-gap-stage click dispatches exactly one analyze POST (35.6845ms)
  ✔ a second click while the analyze request is in flight is ignored (91.2532ms)
  ✔ JD failure retry entry dispatches one analyze POST (38.1400ms)
  ℹ tests 3
  ℹ pass 3
  ℹ fail 0
  ```

- **门禁（整改后）**：
  - `npm install --prefix tests/frontend --no-audit --no-fund` → up to date
  - 全量前端/extension 测试 → **699 passed / 0 failed**（原 696 + 新 3）
  - `node tests/frontend/imports-check.mjs` → `import graph OK`
  - 逐文件 `node --input-type=module --check` → 全部通过


