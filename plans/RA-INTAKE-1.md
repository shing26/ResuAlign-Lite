# RA-INTAKE-1 · item 286 · run_7a6a323327e8

## v1.1 修订记录（2026-12-29，owner 裁决 e4997）

- **入口形态替换**：捕获主入口由 v1 书签小工具改为升级现有油猴脚本 `resualign-collector.user.js`：任意招聘/官网岗位页用通用页启发式与 JSON-LD 提取，配合划词浮层抓取标题、URL、JD 正文，`POST /api/capture` 暂存后给出工作台确认页「去确认页」链接（字段、置信度、低置信高亮、去重提示、原文快照），确认后才入库；服务地址与 Token 继续使用 `GM_setValue`，设置页提供安装与配对引导。
- **书签降级备选**：保留 `src/resualign/static/capture-bookmarklet.js` 与既有 `/api/capture` 链路不删；原书签捕获卡片保留全部功能，降级为「备选」。
- **旧接口保留**：旧 `/api/jobs/local-ingest` 接口保留不删，既有测试与语义不变；油猴脚本不再默认走它。
- **安全与边界不变**：不新增站点专用 DOM 选择器（既有实习僧兼容逻辑不扩大），不读 Cookie / localStorage / sessionStorage 登录态，不绕过登录墙或验证码，不把真实 JD / 简历 / 令牌 / 个人项目名写入仓库。
- **文档同步**：`docs/user-guide.md`、`docs/resualign-collector-install.md`、`docs/adr/0072-generic-capture-and-confirm.md` 与本计划同步。
- **其余交付、边界、安全与签收门不变**：仍由独立验证（绑定 PR 精确 HEAD）→ 证据包 → owner 签收；不合并、不打 tag、不发布、不部署。

## v1.2 修订记录（2026-12-29，owner 反馈 e5014/e5016）

- **背景**：owner 反馈「没有本地 token」（e5014）与「把这个步骤优化掉可以吗，还是做一些便捷的操作设置」（e5016）；v1.1 设置页 Token 值藏在折叠的维护者工具区，油猴卡片仅有「复制本地摄入 Token」按钮，首次配置需手动复制/粘贴。
- **油猴自动配对（0.5.0）**：`resualign-collector.user.js` 通过 `GM_xmlhttpRequest GET {base}/api/settings` 读取 `local_ingest_token` 并自动保存到 `GM_setValue`（`ra_token`）；首次配置只需确认服务地址（从工作台打开自动用 `location.origin`，否则默认/上次保存值）；配置框自动尝试获取 Token 并提供「从工作台自动获取 Token」按钮；手动填写 + 连接自检保留为兜底；服务端重置 Token 后，下次捕获遇到 401 自动重新拉取并重试一次。
- **设置页显眼化**：首屏油猴卡片直接展示本地摄入 Token 状态与复制入口（不再只藏在专家模式折叠区），状态文案明确「已自动配对就绪 · 可复制」；引导改为「装脚本 → 自动配对（无需复制 Token）→ 捕获」；书签备选卡片与功能保留。
- **安全边界不变**：不硬编码 Token、不读 Cookie / localStorage / sessionStorage、Token 不进日志、不新增站点专用 DOM 选择器、不绕登录墙或验证码。
- **语义与旧接口不变**：不改 `/api/capture` 的确认/取消/去重/跨租户/LLM 降级语义；旧 `/api/jobs/local-ingest` 与 `capture-bookmarklet.js` 保留不删。
- **文档与测试同步**：更新 `docs/user-guide.md`、`docs/resualign-collector-install.md`、`docs/adr/0072-generic-capture-and-confirm.md`、本计划与油猴静态/扩展/前端断言；全量 pytest、前端 node --test、ruff、modgraph、css_budget、imports-check、OpenAPI 快照全绿后 push 同一 PR #248，等 CI 全绿并回报新 HEAD，随后由协调方派独立验证 r4。
- **签收门不变**：不合并、不打 tag、不发布、不部署；不碰真实 `.env`/数据，不改无关文件。

【批准 · Shing 2026-12-28 22:27】契约批准，三项全取推荐：①v1 书签小工具；②原文快照随岗位保留；③去重认 URL 或公司+岗位名。批准须先落 item 286 再开工——item 聊天创建即关闭，请以属主身份把批准落 item 286 comment 后开工，回执时告知事件号。

【批准原文落账内容】Shing 2026-12-28 22:27 批准 RA-INTAKE-1 契约派工，三项全取推荐：①v1 书签小工具；②原文快照随岗位保留；③去重认 URL 或公司+岗位名。

【批次标识】item 286（建你名下）· run_7a6a323327e8（objective=RA-INTAKE-1 岗位通用捕获与解析）· 一批次一 run。
【定位】ResuAlign 为完整投递工作流核心（岗位池→筛选→策略卡→对齐→导出→投递记录→复盘），本期只做岗位进来这一步。本期不接 JobFlow（去留 2027-01-03 判定）、不接效招自动同步。
【开工先只读盘点】现有手动导入接口、油猴/扩展现状、岗位表字段、JD profiler 入口，产出复用/替换对照表落 item；与契约冲突停下报 Scout/Shing，不自行改范围。
【形态】独立 worktree / 分支 / PR；基线 ResuAlign-Lite origin/main 最新。
【签收门】Codex 独立验证（新会话，绑定 PR 精确 HEAD）→ 证据包落 item 286 → 呈 Shing → 批准先落 item 286 后才合并；不打 tag、不发布、不部署。
【模型通道】JoyClaw 免费积分优先，耗尽切 opencode-go DeepSeek V4.1 Flash，不在任务中途切换；额度/通道问题回报协调方，不自行换。
【开工回执】回报专属 chat id / item / run / worktree / 分支；卡住报卡点，不静默停滞。

以下为契约全文，范围以契约为准，超出 allowed paths 先停下回报批准，不自行扩大。

---
# 派工契约 RA-INTAKE-1：岗位通用捕获与解析（ResuAlign 工作流第一期）

## 交付

1) **通用捕获书签小工具**：任意页面抓标题+URL+可见正文（优先选中文本），POST 本地捕获接口；零站点专用 DOM 选择器、不读 Cookie/登录态；接口只绑 127.0.0.1+配对令牌（工作台生成），无/错令牌拒绝给可读原因，令牌不进仓库/日志明文。
2) **后端暂存原文快照**（来源标记 capture），复用 JD profiler 解析公司/岗位/城市/职责/要求/学历届别信号，字段带置信度+逐字证据短语；确认页低置信高亮、可改可删，确认后才建岗位，取消不产生半成品；同 URL 或同公司+岗位名重复只提示去重（打开已有/仍新建），不自动合并覆盖；LLM 失败降级手填仍可入库；至多新增 1 次 LLM 调用走现有额度护栏，同原文缓存。
3) **入库岗位同表同状态机**，策略/对齐/导出/投递记录零改动可用；列表显示来源，详情可回看快照与 URL；油猴旧路径保留不删。
4) **文档**：docs/user-guide.md 捕获说明、新 ADR（捕获/解析拆分+回环令牌安全边界+留档去重）、契约副本落 plans/RA-INTAKE-1.md。
5) **合成夹具测试 10 类**：捕获暂存完整、解析证据逐字+低置信标记、确认入库来源正确、取消无岗位、重复去重提示、无/错令牌与非回环拒绝、正文空/超限可读错误不500、LLM失败降级入库、跨租户不可见、书签脚本无招聘域名硬编码静态断言。

## 验收

- 10 类测试全过，全量 pytest/ruff/modgraph 不退化 CI 绿。
- Codex 独立验证（新会话，绑定 PR 精确 HEAD）。
- 安全证据（无令牌被拒实测、监听回环回读）。
- 确认页截图 1280x800（含低置信高亮+去重提示各一例）。
- 真实页面验收 Shing 本人跑（3 站点各捕获一次报字段正确率/手改数，目标每岗手改≤2字段），不进仓库。

## 边界

- 不做站点专用抓取、不绕登录墙/验证码、不自动投递/发送、不改对齐/策略/门禁语义、不把真实 JD/简历/令牌/个人项目名进仓库。
- Allowed paths 按契约，超范围先报批准。
- 模型通道不中途切换。

## 签收门

- 证据包呈 Shing，批准先落 item 后才合并，不打 tag/不发布/不部署。
