# R1 ResuAlign-Lite 侧栏滚动容器

## 背景
侧栏面板整体 280px 宽、max-height 60vh、overflow-y:auto（base 实测），标题、字段列表与 .ra-actions 主操作在同一个滚动容器里；字段一多（15 条实测内容 821px / 可视 504px），「一键全填」被挤出首屏外约 250px，用户要滚到底才能操作。

## Allowed paths（D:/ResuAlign-Lite）
- extension/content.js
- extension/sidebar.css
- tests/extension/*.test.mjs
- plans/design-r1-sidebar-scroll.md（新增，本契约冻结版）

## Acceptance criteria
AC1 只让字段列表区域滚动，主操作（逐字段 / 跳下一个 / 一键全填）固定在面板内始终可见的位置；15 条字段时在 280×60vh 面板里无需滚动即可点到主操作。
AC2 字段少时不留异常空白，面板高度行为不劣化（不高出 60vh、不出现双滚动条）。
AC3 不改填充 / 跳转 / 匹配逻辑，保留 data-ra 属性与现有 DOM 语义；不改变 Shadow DOM 隔离方式。
AC4 不回归 B3 已合入的深色适配（prefers-color-scheme 下样式仍正确）。
AC5 node --test tests/extension/*.test.mjs、node tests/frontend/imports-check.mjs、node scripts/css_budget.mjs 全绿。

## Verification commands
- node --test tests/extension/*.test.mjs
- node tests/frontend/imports-check.mjs
- node scripts/css_budget.mjs
- 截图：15 条字段填充场景，浅色与深色各一张（主操作可见），随 PR 附上

## Forbidden
- 改抓取 / 填充 / 匹配逻辑、改 manifest 权限、加依赖、动 extension 以外文件；顺带改交互或视觉风格。
