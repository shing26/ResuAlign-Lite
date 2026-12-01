# ResuAlign-Lite 展示面残留：挑拣重挂（2026-12-02）

任务 ID：`product-intro-land-20261202`
冻结时间：2026-12-02
裁决来源：owner 于 2026-12-02 在 Orca item 9 选择「按建议逐项落」，其中 ResuAlign-Lite 一项的建议是「挑拣」。

## 背景

`product-intro-resualign` worktree 里有 5 个 tracked 文件的未提交改动（+26/−14），另有一个 untracked 新文件 `src/resualign/static/app/product-surface.js`。只读复核结论：无文本冲突、未被后续提交取代，但要挑拣：

- **保留**：`cli.py`（argparse 帮助文案）、`main.js`（副标题/设置说明/错误页折叠/去专名）、`format.js`（设置模式按钮文案与 aria-label）、`index.html`（标题与维护者入口 title/aria）。
- **暂缓**：`dashboard-view.js` + `product-surface.js` **作为一对**。理由：`product-surface.js` 里硬编码了「HEAD 7698899、CI 未全绿、Stage 3/5 未通过」这类**会立刻过期的外部状态**，不适合作为产品首屏常驻文案；且它与 `dashboard-view.js` 的 `import` 是成对依赖，只提交 import 不提交新文件会 404。

## 操作定义

```sh
git restore src/resualign/static/app/dashboard-view.js
```

`product-surface.js` 保持 untracked 且**不 `git add`**（留在磁盘，等真实产品面 item 14 时再重做）。

## Allowed paths

只允许改动/新增：

- `src/resualign/cli.py`
- `src/resualign/static/app/format.js`
- `src/resualign/static/app/main.js`
- `src/resualign/static/index.html`
- `plans/product-intro-land-20261202.md`（本契约文件）

**禁止**：
- 不改 `src/resualign/static/app/dashboard-view.js`（必须恢复到 HEAD，`git diff HEAD -- <该文件>` 为空）。
- 不 `git add` `product-surface.js`、不 `git add` `docs/PRODUCT_INTRO.md`。
- 不改后端逻辑、测试、CI、依赖、`.env`。
- 不越出上述清单。需要越界时停下 `ask`。

## Acceptance criteria

### A1 — 减法做对了
- `git diff HEAD -- src/resualign/static/app/dashboard-view.js` 输出为空。
- `git status --short` 中 `src/resualign/static/app/product-surface.js` 仍以 `??` 出现（untracked），且**不在** `git diff --cached --name-only` 里。

### A2 — 保留的改动仍在
- `cli.py`：argparse 的 `description` / `epilog` 已改写为定位、示例、离线门禁口径；**参数、选项、子命令一律未变**。
- `format.js`：设置模式按钮文案「常用/维护者」（原「简单/专家」），aria-label 为「配置层级」；`data-action` 值**未变**（E2E 靠它点选）。
- `main.js`：各页副标题人话化、设置页说明改写、错误页请求 ID 折叠、CSV 路径标签去 WorkBuddy 专名。
- `index.html`：标题为「本地求职工作台」；系统设置入口 title/aria 带「维护者工具，按需展开」。

### A3 — CLI 对外契约不变
`cli.py` 的 diff 只允许出现在帮助文本（description/epilog/help 字符串）中。任何参数名、默认值、子命令、退出码的变化都算越界，必须停下 `ask`。

### A4 — 门禁绿
依次执行，全部退出码 0：

```sh
ruff check src/ tests/ benchmarks/ run.py
python -m resualign.tools.modgraph --check
python -m pytest -n auto --cov=resualign --cov-report=term-missing --cov-fail-under=85 tests/
node tests/frontend/imports-check.mjs
```

`imports-check.mjs` 是关键：它验证前端 ESM import 图，能抓出「`dashboard-view.js` 回退了但别处还引用 `product-surface.js`」这类断链。

### A5 — 前端单元测试绿

按 `ci.yml` Stage 1 原文执行（本仓前端用 `node:test`，不是 pytest）：

```sh
npm install --prefix tests/frontend --no-audit --no-fund
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
```

退出码 0。

### A6 — 前端语法检查
```sh
for file in src/resualign/static/app/*.js; do node --input-type=module --check < "$file" || exit 1; done
```
退出码 0。

## Verification commands（Verifier 独立重跑）

Verifier 在同一 worktree、同一 HEAD 上亲自重跑 A4 / A5 / A6，并独立核对 A1 的两条判据。证据绑定：

- `git rev-parse HEAD`
- `git status --short`
- `git diff --numstat origin/main..HEAD`
- 每条命令的完整输出尾部与退出码
- A1 的 `git diff HEAD -- dashboard-view.js` 空输出原文

实现方贴的日志与自评**不构成证据**。

## Forbidden

- 改/删/弱化任何断言、测试或 lint 规则来换通过
- 跳过测试且不记录
- 关闭 lint/typecheck 消除告警
- 实现方自宣通过
- 越出 Allowed paths
- 合并 PR 或改动仓库设置
- `git add -A`（会把 untracked 的 `product-surface.js` 与 `docs/PRODUCT_INTRO.md` 一起带进去）

## 交付物

- 分支 `shing26/product-intro-resualign` 推送到 origin
- PR 指向 `main`，标题 `feat: 文案人话化 + 维护者入口降级`，body 写明：`product-surface.js` 的硬编码 CI 状态不适合作首屏，暂缓到真实产品面（item 14）
- 报告：HEAD SHA、commit、A1/A4/A5/A6 结果、A2 逐项确认

## 回退

```sh
git -C "D:/orca/workspaces/ResuAlign-Lite/product-intro-resualign" restore .
git -C "D:/orca/workspaces/ResuAlign-Lite/product-intro-resualign" clean -fd
```
