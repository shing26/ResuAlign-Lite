# B3 ResuAlign-Lite 侧栏深色/宿主适配

## 背景
侧栏 content.js 样式块全部硬编码 #fff 面板 / #0f172a 文字 / #e2e8f0 边框 / #4f46e5 主色，无 color-scheme、无 prefers-color-scheme；暗色宿主页上是一块突兀白板。sidebar.css 已在 manifest 中作为 web_accessible_resources 暴露，但 shadow root 从未 link，主题化入口预留未接。

## Allowed paths（D:/ResuAlign-Lite）
- extension/content.js（样式块改为 :host 变量 + prefers-color-scheme 深色覆盖）
- extension/sidebar.css（可整理为变量载体）
- extension/manifest.json（仅当需要把 sidebar.css 保持/加入 web_accessible_resources）
- tests/extension/*.test.mjs（新增或增补断言）
- plans/design-b3-sidebar-dark.md（新增，本契约冻结版）

## Acceptance criteria
AC1 prefers-color-scheme: dark 下，面板背景为深色 token，正文对比度 ≥ 4.5:1（大字 ≥ 3:1）。
AC2 浅色下与现状一致：现有浅色截图 diff 无差异，或差异逐条说明并获认可。
AC3 样式块内不再有裸色值（token 定义处除外）；主色 #4f46e5 上的前景对比度 ≥ 4.5:1。
AC4 只响应 prefers-color-scheme，不采样宿主背景；默认跟随系统（不新增设置面板、不引入存储迁移）。
AC5 node --test tests/extension/*.test.mjs、node tests/frontend/imports-check.mjs、node scripts/css_budget.mjs 全绿。

## Verification commands
- node --test tests/extension/*.test.mjs
- node tests/frontend/imports-check.mjs
- node scripts/css_budget.mjs（若因本次合理增长触顶，须在 PR 说明并给出新预算依据）
- 截图：emulateMedia colorScheme dark/light 各一张（面板 + FAB），随 PR 附上
