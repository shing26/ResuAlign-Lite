# 契约 — ResuAlign-Lite 侧栏加载/失败/过期状态机（R2，冻结 v1.0）

## 基线
仓库 shing26/ResuAlign-Lite，base = origin/main `076c8b6`（R1 已合入，2026-12-05 核实；开工时以 origin/main 最新为准并在 PR 记录实际 base SHA）。
事实（冻结前已在 `extension/content.js` 上核实，224 行）：
- `:191-216` `toggle()`：首次打开先 `buildSidebar({})`（面板 `hidden=true`），把「正在从本地 ResuAlign 服务拉取档案…」写进 entries 区，但面板仍隐藏——**加载态用户看不到**。
- `:204-206` 成功后 `sidebarHost.remove(); sidebarHost = null; buildSidebar(core)`——整块销毁重建，**闪烁**。
- `:208-210` stale 直接用 `statusNode.textContent = ...`，不带 `ra-error`，走默认 `--ra-status`（绿色 #059669）——**过期用成功绿**。
- `:212-214` 失败只把 entries 换成错误文案，`.ra-actions` 两个按钮仍可点（entries 为空，点了也只是报错）。
- `:98-99` `.ra-status` / `.ra-error` 只有两态；`:47-48` 浅色、`:65-66` 深色两套 host token（--ra-status/--ra-error）。
- 现有测试是 node:test + 静态正则断言（见 `tests/extension/sidebar-theme.test.mjs`）；`scripts/css_budget.mjs` 是只降不升的棘轮门禁。

## Allowed paths
- `extension/content.js`
- `tests/extension/sidebar-state.test.mjs`（新增）
- `plans/design-r2-sidebar-states.md`（契约原样 + 实施记录）

## Acceptance criteria
- **AC1 单一面板、无重建**：加载成功后不再 `sidebarHost.remove()` 后重建；条目渲染抽成可复用函数填充现有 `[data-ra="entries"]`；打开/收起状态保持，无面板闪烁（静态论证：加载路径不含 remove/重建）。
- **AC2 可见加载态**：打开面板立即显示加载态（面板可见、entries 区「加载中…」），容器带 `aria-busy="true"`；加载结束后清除；`.ra-actions` 两个按钮加载期间 `disabled` 且有禁用视觉。
- **AC3 失败态与重试**：失败时面板可见、显示错误文案（`ra-error` 语义）、提供「重试」按钮（重跑加载）；失败期间 `.ra-actions` 按钮 `disabled`；重试成功后填充条目、恢复按钮、清除错误。
- **AC4 过期态用警告色**：stale 时状态行走警告语义（新类/属性，用 `--ra-warn` 一类的 token，浅色与深色两套 host token 都要给），不得再用成功绿；该文字与面板背景对比度两套主题都实算 **≥4.5:1**，换算与比值写进 PR。
- **AC5 不回归**：R1 的滚动结构不变（`.ra-actions` 仍在滚动区之外、面板仍 280px / max-height 60vh）；填充/跳转/匹配逻辑与 `data-ra` 属性不变；Shadow DOM 隔离不变；不新增依赖。
- **AC6 测试**：新增 `tests/extension/sidebar-state.test.mjs`（node:test 静态断言风格），覆盖：存在 aria-busy、重试入口、按钮禁用、warn 令牌/类、加载路径无 `sidebarHost.remove()`；断言在旧实现下失败（PR 写论证）。
- **AC7 门禁全绿**：`node --test tests/extension/*.test.mjs`、`node tests/frontend/imports-check.mjs`、`node scripts/css_budget.mjs` 全过；css_budget 任何指标不得变差——新增规则若撑破预算，须在同文件删除/合并冗余规则抵消。

## Verification commands（实现方亲自跑，Verifier 重跑）
```
node --test tests/extension/*.test.mjs
node tests/frontend/imports-check.mjs
node scripts/css_budget.mjs
```

## Forbidden
- 改 R1 的滚动结构或把主操作移回滚动区；改填充匹配逻辑；改 `manifest.json`；新增依赖。
- 改或弱化既有测试；删测试；改 css 预算基线/阈值让命令变绿。
- 合并、关闭 PR。

## 工作要求（R2 / Cc item 90）
1. 在 D:/ResuAlign-Lite 的独立 worktree/分支工作（建议 feat/design-r2-sidebar-states），不要动主工作树。
2. 第一个 commit 把上面契约原样写入 plans/design-r2-sidebar-states.md。
3. 开工前先 git fetch origin 并记录实际 base SHA（本契约按 076c8b6 核实；若 main 已前移，按最新重核事实并在 PR 记录）。
4. 只改 Allowed paths 内的文件；超出即停并回报。
5. 亲自跑完全部 Verification commands，贴命令与结果到 PR 描述；css_budget 是只降不升的棘轮，新增规则若撑破预算须在同文件删除/合并冗余抵消。
6. 开 PR 指向 main；PR 描述含契约摘要、改动面、验证结果、AC6 的“旧实现会红”论证、风险。
7. 你拥有这个 PR 直到可以合并：盯 CI 与 review，失败或被打回自行修，修好再回报。不要合并、不要自行关闭。
8. 完成后回报：分支、HEAD SHA、PR 完整 URL、CI 状态。
9. 不引入新依赖、不改设计语言、不做契约外的顺手重构。
