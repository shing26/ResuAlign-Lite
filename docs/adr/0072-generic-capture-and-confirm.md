# ADR-0072：通用捕获与确认入库（捕获/解析拆分、回环令牌边界、留档去重）

- 状态：已采纳（2026-12-28，RA-INTAKE-1；v1.1 入口修订 2026-12-29 e4997；
  v1.2 自动配对修订 2026-12-29，owner 反馈 e5014/e5016）
- 关联：ADR-0057（采集器入库字段与去重修复）；ADR-0028（油猴采集器）；
  ADR-0071（岗位策略层）；#100（统一 JSON 错误形状）；#103（节点熔断）

## 背景

现有岗位入库依赖粘贴 JD、CSV/JSON 导入和油猴采集器。油猴脚本需要安装与
按站点维护选择器，用户在任意招聘页或公司官网看到合适岗位时，仍要复制粘贴
或依赖站点适配。需求是：任意页面一键把标题、URL 与可见正文带到本机工作台，
先核对再入库；不能产生半成品岗位，不能绕过登录墙，也不能在解析失败时卡住
整个入库流程。同时真实岗位 JD 需要留档以便回看，重复岗位只能提示去重而不
自动合并覆盖已有记录。

2026-12-29 owner 裁决 e4997 将捕获入口形态修订为 v1.1：油猴脚本为主入口，
书签小工具降级为备选；捕获/解析拆分、确认入库、回环令牌边界、留档与去重等
其余决定不变。

## v1.1 修订（2026-12-29，owner 裁决 e4997）

- **入口形态**：捕获主入口改为升级现有 `resualign-collector.user.js`：任意
  招聘 / 官网岗位页用通用页启发式与 JSON-LD 提取，配合划词浮层抓取标题、
  URL 与 JD 正文，`POST /api/capture` 暂存后给出「去确认页」链接，在工作台
  确认页核对字段、置信度、低置信高亮、去重提示与原文快照后确认入库。服务
  地址与 Token 继续使用 `GM_setValue`；设置页提供安装与配对引导。
- **书签备选**：`src/resualign/static/capture-bookmarklet.js` 与既有
  `/api/capture` 链路保留不删；设置页原书签卡片保留全部功能并标记为「备选」。
- **旧接口保留**：旧 `/api/jobs/local-ingest` 接口保留不删，既有语义与测试
  不变；油猴脚本不再默认调用它。
- **边界不变**：不新增站点专用 DOM 选择器（既有实习僧兼容逻辑不扩大），
  不读 Cookie / localStorage / sessionStorage 登录态，不绕登录墙或验证码，
  不把真实 JD / 简历 / 令牌 / 个人项目名写入仓库。

## v1.2 修订（2026-12-29，owner 反馈 e5014/e5016）

- **自动配对替代手动复制**：`resualign-collector.user.js`（0.5.0）在首次配置
  或打开配置框时，通过本机 `GET /api/settings` 读取 `local_ingest_token` 并
  自动保存到 `GM_setValue`（`ra_token`）；若从工作台页面打开，默认服务地址取
  `location.origin`，否则用默认/上次保存值。配置框自动尝试获取 Token，保留
  「从工作台自动获取 Token」按钮，手动填写与「连接自检」继续作为兜底。
- **重置后自动刷新**：服务端重置 Token 后，脚本在下次捕获遇到 401 时自动
  重新拉取 Token 并重试一次；自动刷新失败才清空本地 Token 并弹出配置框。
- **设置页显眼化**：首屏「油猴捕获岗位」卡片直接显示 Token 状态与复制入口
  （不再只藏在折叠的维护者工具区），引导文案改为「装脚本 → 自动配对（无需
  复制 Token）→ 捕获」；书签备选保留全部功能。
- **安全边界与其它语义不变**：不硬编码 Token、不读 Cookie /
  localStorage / sessionStorage、Token 不进日志、不新增站点专用 DOM 选择器、
  不绕登录墙或验证码；`/api/capture` 的确认、取消、去重、跨租户与 LLM 降级
  语义，以及旧 `/api/jobs/local-ingest` 的行为均不变。

## 决策

1. **捕获与解析拆分**：v1.1 主入口使用升级后的油猴脚本
   `resualign-collector.user.js`：通用页启发式 + JSON-LD 识别，配合划词 /
   区域 / 整页兜底，只读取页面标题、URL 与可见正文（优先选中文本），
   `POST /api/capture` 暂存后由用户打开确认页；脚本通过本机
   `GET /api/settings` 自动获取并保存本地摄入 Token（`GM_setValue`），首次
   无需手动复制，手动填写与连接自检仅作兜底。书签脚本
   `src/resualign/static/capture-bookmarklet.js` 保留为备选，只读取
   `document.title`、`location.href`、优先 `window.getSelection()`、否则
   `document.body.innerText`；两者都不读取 Cookie / localStorage /
   sessionStorage / 登录态，不登录、不自动投递。书签脚本内只有
   `__RESUALIGN_SERVER__` 与 `__RESUALIGN_TOKEN__` 占位符；工作台在设置页用
   当前 origin 与本地摄入 Token 实时替换后生成 `javascript:` 书签 URL，真实
   Token 不进仓库。
2. **回环 + 配对令牌安全边界**：`POST /api/capture` 走独立依赖
   `get_capture_user`：先校验客户端地址是本机回环
   （`is_loopback_host`，非回环 403 `non_loopback`），再校验
   `X-ResuAlign-Token` 对应的配对 Token（缺失 401 `missing_token`，错误或已
   重置 401 `invalid_token`，均返回可读 `reason` 与 `action`）。Token 复用
   工作台设置的本地摄入 Token，支持重置使旧书签立即失效；服务默认监听
   `127.0.0.1`。CORS 只放行 `Content-Type` 与 `X-ResuAlign-Token`，鉴权
   边界由回环与 Token 承担。日志只记录 `capture_id` / 租户 / 字符数，不记录
   Token 或请求头明文。
3. **暂存原文快照与显式确认**：新增 `capture_snapshots` 表（按租户隔离）保存
   `source='capture'`、URL、页面标题、原始正文、正文 SHA-256、状态
   （`pending` / `confirmed` / `canceled`）、解析结果、确认值与关联 `job_id`。
   `POST /api/capture` 只创建 `pending` 快照，不创建岗位；确认页通过
   `GET /api/capture/{id}` 读取，`POST .../confirm` 才调用现有
   `JobLibraryStore.create_job`（`source_type='capture'`、`status='draft'`），
   随后把快照标记为 `confirmed` 并链接岗位。取消只把快照标记为 `canceled`，
   不产生任何岗位；已确认再次确认幂等，已取消再确认返回 409。
4. **解析复用与降级**：确定性基线（正则 + 分节启发式，零 LLM）先给出可手改
   字段，保证模型失败也能入库。LLM 解析至多新增 1 次调用，复用
   `_structured_or_json`、`schema_registry.CaptureParseSchema`、
   `prompt_versions.CAPTURE_PARSE`、`ContentCache`（租户 / 模型 / 提示词版本
   / 原文哈希与 JD profiler 同源约定）与每日额度护栏（`enforce_daily_llm_cap`）。
   相同原文命中缓存则 0 次调用；失败、超时、无配置或额度不足均返回
   `llm_status='degraded'` 与可读错误，不阻断手填确认。
   字段统一为 `value/confidence/evidence`（列表项为 `text/confidence/evidence`），
   `evidence` 必须是原始正文的逐字子串；不可验证的证据会被丢弃或替换为原文
   行并降低置信度。低于 0.6 或缺少逐字证据的字段由服务端
   `low_confidence_fields` 标出，并让确认页高亮。

   **与 JD profiler 的关系**：不扩展 `JDProfile` 模型，因为新增公司、岗位、
   城市、职责、学历届别与逐字证据会改变现有对齐/画像契约。捕获解析只新增
   专用 schema 与提示词版本，复用 profiler 的调用、缓存、额度与降级通道；
   `profile_jd` / `proactive_jd_profile` 入口与行为保持不变，不增加第二次
   LLM 调用。
5. **留档与只提示去重**：原始快照随岗位保留，`GET /api/jobs/{job_id}` 返回
   `capture`（URL、原始正文、确认字段），列表摘要保留 `source_type` 供前端
   显示「页面捕获」来源标记。确认前后按归一化 URL 或归一化「公司 + 岗位名」
   计算重复提示（`find_duplicate_hints`），仅提示「打开已有 / 仍新建」，不自动
   合并或覆盖。用户确认「仍新建」时以 `capture:<capture_id>` 作为独立
   `dedupe_key` 创建新行，已有岗位保持不动。旧的 `/api/jobs/local-ingest`
   接口、粘贴与导入路径继续保留，语义不变；油猴脚本不再默认调用旧接口。
6. **边界**：不做站点专用抓取、不绕登录墙或验证码、不自动投递或发送、不接
   JobFlow 或效招自动同步；不改对齐、策略或门禁语义；v1 不新增迁移，仅用
   `CREATE TABLE IF NOT EXISTS` 建表。

## 后果

- 用户可在任意岗位页用油猴脚本一键带入岗位原文，先确认后入库；不装油猴时
  书签小工具作为备选；取消不留下半成品。
- 每次确认前至多新增 1 次 LLM 调用，同原文走缓存并受每日额度护栏约束；
  模型不可用时仍能手动完成入库。
- 书签包含本机配对 Token；重置 Token 后需要重新把设置页按钮拖回书签栏。
  油猴脚本会通过本机 `GET /api/settings` 自动获取 Token，并在捕获遇到 401 时
  自动重新拉取与重试，无需手动重填；Token 仍不进入仓库与日志。
- 原始正文可能带页面导航或页脚杂音：确认页允许编辑 JD 正文，同时仍保留未
  编辑的原始快照用于回看。
- 同公司 + 同岗位名可能误报为重复（不同城市/批次），因此「仍新建」始终可用，
  系统永不自动合并或覆盖。
