# CSS 结构债基线更新：2026-10-25 → 2026-12-02

- 日期：2026-12-02
- 关联：ADR-0069（职位大厅与投递看板合并为单一职位页）、ADR-0070（岗位列表摘要投影）、#206 之后 main 上的 CI 红灯
- 结论：**判定二 = 有记录的基线更新**，不是真收敛。旧基线文件
  `docs/reports/css-debt-2026-10-25.json` 一字未改；新基线为
  `docs/reports/css-debt-2026-12-02.json`，`scripts/css_budget.mjs` 的默认
  路径改指向它。比较逻辑（`after <= before`）与指标列表均未改动。

## 1. 为什么基线过期

基线 `fa25c7f`（2026-10-25）之后，`src/resualign/static/styles.css` 只被三个
提交改过（`git log --since=2026-10-25 -- src/resualign/static/styles.css`）：

| 提交 | 日期 | 主题 | styles.css (+/-) |
| --- | --- | --- | --- |
| `bbd80926` | 2026-11-21 | 统一求职工作台与列表摘要投影（ADR-0069/0070） | **+2020 / -5** |
| `eee865a` | 2026-11-22 | unslop 精修求职工作台（卡片减负 / 匹配分签名 / 移动端去重） | +158 / -149 |
| `6b5c24f` | 2026-11-25 | 待推进五段分组 + 驾驶舱待定稿优先 | +156 / 0 |

`git diff --numstat fa25c7f..origin/main -- src/resualign/static/styles.css`
= **+2185 / -5**（净 +2180 行），基线没有跟着动，所以 Stage 5 从
`bbd80926` 起连续 10 次红。

## 2. 指标对照（基线 vs 更新前）

| 指标 | 2026-10-25 基线 | 2026-12-02 当前 | 变化 |
| --- | --- | --- | --- |
| 规则块数 | 1792 | 2110 | **+318** |
| 重复定义次数 | 145 | 146 | **+1** |
| 重复选择器组数 | 119 | 120 | **+1** |
| 断点数量 | 7 | 9 | **+2** |
| CSS 字节数 | 300684 | 347682 | **+46998** |
| CSS gzip 字节数 | 64273 | 71095 | **+6822** |
| `.topbar` 定义次数 | 11 | 11 | 0 |
| 硬编码动效时长 | 8 | 8 | 0 |
| 零引用 token | 0 | 0 | 0 |
| JS 内联 style 属性 / 写入 / 颜色字面量 | 0 / 0 / 0 | 0 / 0 / 0 | 0 |

（当前值 = 本次改动后运行 `node scripts/css_audit.mjs` 的结果；本次只新增了
job-hall 页头一个按钮、其 900 档 `order` 规则与一段规则注释，字节数比修复前
347303 多 379。）

## 3. (a) 这 2000+ 行 CSS 对应哪些真实功能

全部 318 个新增规则块都是 `.jh-*` 选择器，集中在 `styles.css` 的
`/* 职位大厅（Job Hall） */` 段（约 **13168–15336 行**），由
`src/resualign/static/app/job-hall.js` 渲染。逐项对应 ADR-0069 的决策：

| CSS 段 | 对应 DOM / 功能 | ADR-0069 决策 |
| --- | --- | --- |
| `.jh-head` / `.jh-pagehead` / `.jh-pagehead__actions` / `.jh-viewtoggle` / `.jh-menu` | 单一 `#/jobs` 页头、列表/看板切换、批量处理/数据菜单、添加岗位、粘贴 JD | 决策 1/2（单一规范路由 + 双视图） |
| `.jh-scope` / `.jh-search` / `.jh-filters` / `.jh-quick` | 招聘类型、关键词、城市/职能/职级/薪资/状态/匹配分筛选，列表与看板共享 | 决策 2/4 |
| `.jh-metrics` / `.jh-progress` / `.jh-conversion` / `.jh-lanes` | 求职进度概览、转化率、待推进五段分组（`6b5c24f`） | 决策 6 + 后续迭代 |
| `.jh-workspace` / `.jh-list` / `.jh-job` / `.jh-board` | 宽屏三栏列表 + 看板视图 | 决策 2/5 |
| `.jh-detail` / `.jh-detail--drawer` / `.jh-match` / `.jh-facts` | 详情三栏 / 窄屏抽屉、匹配分四维、岗位要求 | 决策 5/6 |
| `.jh-empty` / `.jh-loading` / `.jh-recommended` | 空态、加载态、按简历推荐 | 决策 2/6 |
| `@media (max-width: 1400px)` / `(max-width: 1200px)` | 三栏 → 两栏 → 详情抽屉的两级收窄 | 决策 5（窄屏统一为抽屉/全屏） |

`bbd80926` 同时新增 `job-hall.js` **+1985 行**、`job-hall-model.js` **+403 行**，
并删减旧 `kanban.js` **-418 行**（`50/418`），即把两套页面合成一套；CSS 是这套
新页面的样式面，不是无人引用的历史包袱（`zeroRefCount` 仍为 0）。

## 4. (b) 为什么不能删

- `#/jobs` 是唯一保留的职位路由（ADR-0069 决策 1），`#/job-hall` 只做重定向；
  `kanban.js` 的旧渲染器已退场（决策 8）。删掉 `.jh-*` 样式等于把职位页的
  布局、筛选、列表/看板、详情抽屉和空态一起删掉。
- 这些选择器与 `job-hall.js` 的模板一一对应，不是死代码：`.jh-*` DOM 全部由
  `job-hall.js` 渲染，`job-hall-model.js` 只提供数据与投影（其中 `jh-` 出现 0 次）：
  `node scripts/css_audit.mjs` 的零引用 token 仍为 0，JS 内联 style 写入仍为 0。
- 前端有 657 个 node:test 用例如实断言这些结构与样式规则存在
  （`tests/frontend/job-hall.test.mjs`、`alignment-gap.test.mjs`、
  `css-architecture.test.mjs` 等），删样式会直接改红 Stage 1。

## 5. (c) 多少是必要的、多少是债，债怎么还

**必要**：功能骨架与响应式阶梯是必要的——页头/工具条、筛选面板、列表与
看板、详情三栏/抽屉、空/错/载入态，以及 1400 / 1200 / 900 / 640 四档收窄。
这占新增规则块的绝大多数，且与 ADR-0069 的交互一一对应。

**债**（可量化、可单独还）：

1. **追加式覆盖导致的同上下文重复**：审计净增 +1 个重复选择器组 / +1 次重复
   定义。明细脚本（`node scripts/css_duplicates.mjs`）显示新增的重复组全部落在
   `.jh-*`，其中同一选择器被追加 3–4 次的有 `.jh-workspace`（×4）、
   `.jh-detail`（×4）、`.jh-pagehead__actions`（×4）、`.jh-add`（×3）、
   `.jh-head__row`（×3）等；不少是后一个块只覆盖前一个块的一两个声明。
2. **两级新断点**：`@media (max-width: 1400px)` ×1 与
   `@media (max-width: 1200px)` ×2 各自成块，同一收窄意图分散在两个媒体块里，
   增加了规则块数与后续维护面。
3. **`eee865a` / `6b5c24f` 的追加**：+158 与 +156 行中有一部分是对前述规则的
   再覆盖（如移动端 `.jh-add`、`.jh-pagehead__actions` 在 640 档重复出现）。

**还债计划（不阻塞本次 CI 修复；新基线本身就是只降不升的棘轮）**：

1. **P1（下一个 CSS 债 PR）合并同上下文重复**：把 `.jh-workspace` /
   `.jh-detail` / `.jh-pagehead__actions` / `.jh-add` 的追加块按最终生效声明
   合并成单块，目标先把 `duplicateSelectorGroups` 从 120 压回 119 以下、
   规则块数下降 20–40。
2. **P2 断点阶梯收敛**：把 1400 与 1200 的 `.jh-workspace` / `.jh-detail`
   收窄合并到同一个 `@media (max-width: 1200px)` 阶梯，保留 1400 档只在确有
   独立断点需求时使用，目标断点数从 9 回到 8。
3. **P3 建立视觉回归后再动刀**：Stage 6 视觉快照目前是 advisory，P1/P2 前先
   为 `#/jobs` 的列表/看板/详情三态补快照，再按 `node scripts/css_budget.mjs`
   的棘轮逐轮下降。

## 6. 本次没有做什么

- 没有直接改 `docs/reports/css-debt-2026-10-25.json` 的任何数字。
- 没有放宽 `scripts/css_budget.mjs` 的 `after <= before` 比较或指标列表；
  只改了默认基线路径一处。
- 没有为了过门禁而删规则/删选择器/加 `!important` 或内联样式。

## 7. 复现

```bash
node scripts/css_audit.mjs                      # 当前读数
node scripts/css_budget.mjs                     # 对新基线比较，应 exit 0
node scripts/css_duplicates.mjs --top 20        # 重复选择器明细
git diff --numstat fa25c7f..origin/main -- src/resualign/static/styles.css
```
