# ResuAlign 六页视觉对齐证据

本目录保存 2026-12-23 在 `1280x800` 视口、浅色主题下拍摄的六页实现截图，以及与
`docs/design-samples/` 六张样板的并排对照图。每张 `compare-*.png` 左侧为样板，
右侧为实现。

## 拍摄条件

- 本地服务：隔离数据目录 `C:/Users/Shing/AppData/Local/Temp/ra-six-data`
- 前端状态：登录态使用现有本地个人模式；路由与数据全部来自当前 API 返回
- 浏览器：Playwright Chromium，`1280x800`，`prefers-reduced-motion: reduce`
- 六页加载完成后控制台错误：`[]`（0 条）
- 工作台样例岗位：`c5dba44dd37b4b439f87f132ac10feba`（`usable_diffs = 3`）
- 页面数据与样板演示数据不同时不伪造数字；空态、未诊断与未创建版本均按真实状态显示

## 文件

| 页面 | 实现截图 | 样板并排图 |
| --- | --- | --- |
| 驾驶舱 | `impl-dashboard.png` | `compare-dashboard.png` |
| 投递复盘 | `impl-review.png` | `compare-review.png` |
| 对齐工作台 | `impl-workspace.png` | `compare-workspace.png` |
| 职位 | `impl-jobs.png` | `compare-jobs.png` |
| 简历中心 | `impl-resume.png` | `compare-resume.png` |
| 系统设置 | `impl-settings.png` | `compare-settings.png` |

## 逐页核对

### 共性

- 六页侧栏均显示「今日投递」卡，已投/待投计数来自现有岗位数据。
- 六页顶栏右侧均保留 `+` 添加岗位按钮，点击沿用现有 `show-add-job` 动作。
- 六页均为浅色主题、中文界面；未写入演示专用数字或虚构字段。

### 驾驶舱

- 顶部四指标条位于首屏最上方。
- 其下是四段并排投递漏斗；原完整漏斗保留在「查看明细」折叠入口。
- 下半左栏为「快速继续 + 最近岗位动态」，右栏为「岗位高频技能 + 今日待投」。
- 高频技能首屏展示真实需求前 2 项，并保留总数与完整入口；「今日待投」卡首屏可见。

### 投递复盘

- 左栏为「本周投递节奏」与「对齐有效性」，右栏为「需要处理」。
- 无投递记录时仍保留 7 天柱状槽位与真实空态引导，不编造节奏数字。
- 保留快速标注、归因与动作列表。

### 对齐工作台

- 首屏为三栏：左岗位分析/核对、中简历精修、右 A4 定稿预览。
- 首屏可见三维匹配条、硬技能 chips 与左栏 JD 逐条核对；中栏拦截卡（`data-graft-blocked-gate`）
  位于简历精修摘要之后、diff 列表之前，1280×800 首屏可见。
- 原「定稿已保存」面板移到 diff/A4 区域之后，不再挤出三栏同屏；三栏 pane/tab 与
  Live Sheet 契约节点保持不变。
- 底部「投递守卫」操作条常驻可见；记录投递与守卫逻辑沿用原有实现。

### 职位

- 五桶统计条下仅保留折叠的原统计入口，不再纵向重复铺开第二层统计条。
- 数据菜单补齐「批量预分析 / 批量对齐 / 按简历推荐」，分别复用现有批量与推荐动作。
- 侧栏显示今日投递与岗位快捷卡；下方保持左筛选、中列表、右详情三栏及原有跟踪入口。
- 列表卡收敛垂直间距与行高、长公司名单行省略，1280×800 首屏中栏可见 5 张完整岗位卡
  加第 6 张开头；四列跟踪、久开标注、快捷卡弹窗与全部既有动作保留。

### 简历中心

- 版本库保留四张卡：真实版本显示当前标记、ATS（未诊断时如实显示）、项目清单与
  当前/导出/版本历史操作；未创建槽位只提供创建入口。
- `matchResume` 改为按四个方向词表对真实简历标题/正文评分并按 `resume_id` 去重；
  当前 `/api/master-resumes` 的 7 份真实简历使四张卡全部落到真实版本（AI 应用开发 85、
  后端全栈/Agent·RAG 未诊断、Java 80），不再出现「未创建」骨架。
- 版本库下方保留「每版最多 3 个项目」规则条。
- 下半部为左简历列表、中主简历详情 + 版本时间线、右 ATS 诊断/网申档案/扩展回填/
  油猴采集三栏。

### 系统设置

- 简单模式下为两栏：左栏连接 AI 助手（含余额分型条）、本地数据、主题三选；
  右栏为登录与个人模式、专家模式折叠、维护。
- 模式文案统一为「简单/专家」；专家态在原页展开自动化规则、本地摄入 Token、
  扩展配对状态与节点分工。
- 余额分型条使用 `/api/settings/status` 的 `daily.calls / cap / remaining / blocked`
  渲染真实进度轨道；`cap` 为空时如实显示「未设上限」空态条与今日调用次数，不编造金额。
- 本地数据卡显示真实 `job_table.path`（岗位总表 CSV）与 `job_table.jd_dir`（JD 库目录），
  并保留岗位/主简历/投递记录计数；不把路径伪称为其他目录。
- 维护卡保留整库备份/还原指引，并补齐真实入口：整库备份与还原、重建推荐索引
  （`data-action="rebuild-embeddings"` → `POST /api/jobs/embeddings/rebuild`）、恢复默认设置。
- 认证异常时显示 401 提示与登录入口（沿用现有 `syncAuthControls` 与 `/api/auth/status`）。

## 本轮修复与限制说明

- 2026-12-23 复核 PR #244 时修复：版本库真实匹配与完整卡面、余额条/数据目录/维护入口、
  职位页列表密度、工作台拦截卡与定稿面板同屏顺序。
- 2026-12-23 独立验证 FAIL 后二次整改：
  - 顶栏 `+`：六页点击均复用既有 `show-add-job` 流程；职位页打开内联 `data-form="job-create"`
    并滚动到表单，其余五页直接用弹窗挂载同一份 `JOB_CREATE_FORM_HTML`（复用既有 submit/cancel
    事件委托，不新增后端）。六页点击后 400ms 实测 `form_after=1`、`form_visible=true`。
  - 侧栏计数与驾驶舱待投：改用 `/api/dashboard.kpi`（`jobs` / `applied` / 其余终态）与
    `/api/review.stage_distribution` 的全库口径，不再从 `limit=500` 列表推算；实测六页侧栏
    均为「已投 2 · 待投 572」，驾驶舱「今日待投」为「572 个待推进岗位」。
  - 简历中心首屏：压缩版本库四卡、主简历预览与右栏卡片；1280×800 下 `data-resume-center-grid`
    y=355，版本时间线 y=592–686，右栏四卡 y=355–509（ATS）、517–597（网申档案）、
    605–684（浏览器扩展回填）、692–772（油猴采集）均完整可见。
  - 系统设置首屏：压缩左栏卡片间距与表单行高；`data-graft-theme` y=609–696，三个主题按钮
    y=655–687 完整可见；两栏、余额条、本地数据路径、右栏登录/专家折叠/维护形态保持不变。
- CSS 结构债基线 `docs/reports/css-debt-2026-12-02.json` 随六页视觉对齐样式刷新；
  规则块 2467、重复定义 179、CSS 395007 字节 / gzip 76578 字节，`node scripts/css_budget.mjs` 通过。
- 已知限制：真实 ATS 诊断仅部分简历存在，无诊断的卡如实显示「ATS 未诊断」；
  本地实例未配置每日 LLM 上限，故余额条显示未设上限空态。

## 主流程实跑证据

`flow/flow-log.json` 记录在独立数据目录 `C:/Users/Shing/AppData/Local/Temp/ra-six-data`
上的真实调用链（NVIDIA `nvidia/nemotron-3-ultra-550b-a55b`，未造假数据）：

1. `import_jd` → `POST /api/jobs` 返回 201，岗位 `c5dba44dd37b4b439f87f132ac10feba`。
2. `start_alignment` → `POST /api/jobs/{job_id}/workbench` 返回 202，任务
   `3e818af2e114471fa369bed6309b4c57`；103.3 秒后 `succeeded`，产出 3 条可用建议、
   0 条拦截，落库 `usable_diffs=3`。
3. `accept_diffs` / `save_final_draft` → 采纳 3 条建议并保存定稿 v1
   （`POST /api/jobs/{job_id}/final-draft` 200）。
4. `export_markdown` → `POST /api/jobs/{job_id}/exports` 返回 200，
   4047 字符 Markdown 与 `final_draft_sha256`。
5. `record_application` → `POST /api/jobs/{job_id}/application` 返回 200，
   绑定 `final_draft_version=1` 与 `draft_sha256=469925db46…`，状态 `applied`。
6. `flow/guard-after-record.png` 为改版后工作台守卫条截图：记录投递后显示
   「已记录投递」「定稿已保存」「可确认后续终态」「重复投递已拦截」，
   且不再出现「记录投递」按钮；未投递岗位仍显示「待投递 / 记录投递 /
   重复拦截待生效」。守卫呈现位置在各页对齐后仍固定在工作台底部。

后端 `list_application_snapshots` 仅由状态迁移路径（如看板拖动）写入快照；
本次记录投递走 `/api/jobs/{job_id}/application` 写入 `job_applications`，
因此 `snapshots` 为空、`timeline` 有 4 条事件。这是现有后端行为，未作改动。
