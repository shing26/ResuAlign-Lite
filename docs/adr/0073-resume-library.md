# ADR-0073：简历中心版本库（自定义岗位方向 + 主简历确定性同步）

- 状态：已采纳（2026-12-30，RA-RESUME-LIB-1 / item 288）
- 关联：ADR-0065（简历 × 岗位排序候选集）；ADR-0071（岗位策略层固定方向词表）；
  ADR-0066（Final Draft 版本化）；ADR-0013（租户与工作区存储）

## 背景

简历中心的「版本库」此前只有前端展示：`graft.js` 按标题/正文关键词把
`/api/master-resumes` 的普通主简历启发式匹配到固定四类方向（AI 应用开发版 /
后端全栈版 / Agent·RAG 版 / Java 版），没有方向表、版本实体或规则字段；
「创建此版本」只是打开空白新建主简历表单，「项目规则」是从正文临时截取的前
三行文本。Owner 反馈：别人不一定投这些岗位，方向必须可自定义；版本库不应
重复手填简历/规则，应以主简历为数据源自动同步。

## 决策

1. **领域实体显式持久化**：在 `MasterResumeStore` 同库新增
   `resume_directions`（岗位方向）与 `resume_variants`（定向版本配置）两张表
   （migration 5，只新增、不改写既有 `master_resumes` / `resume_versions` 行，
   旧库迁移幂等、fresh schema 同构）。定向版本本身继续以 `master_resumes` 行
   承载正文与不可变 `resume_versions` 历史，因此工作台、导出、诊断等既有读取
   路径无需新模型；`resume_variants` 只存版本级配置与同步状态。
2. **显式来源与一方向一活跃版本**：每个 variant 必须绑定同租户 canonical
   主简历 `source_resume_id`（禁止 variant→variant 链接），不得用
   `localStorage.currentResumeId` 或 `in_use` 推断来源。每个 tenant + active
   direction 最多 1 个 active variant；归档 variant 可保留多个历史。归档
   direction 不删除其 variant，恢复后重新可见（恢复时若同名冲突返回
   `direction_name_conflict`，并排到末尾）。
3. **不写死四类**：移除 `RESUME_VERSION_LIBRARY` / `VERSION_MATCH_HINTS` 与
   `versionLibraryHtml()`。四类只作为 `resume-library.js` 中的可选推荐模板
   （`RESUME_DIRECTION_TEMPLATES`），仅在用户点击后创建普通自定义方向，绝不
   自动落库；新租户初始为空态。既有四张卡的匹配都是前端临时投影，不存在需
   迁移的数据行。
4. **正文只读投影**：v1 不允许 variant 级正文手工修改；variant 正文是源主简历
   的确定性投影。`PATCH /api/master-resumes/{id}`、`/rollback` 对 variant
   承载体返回 409 `variant_content_read_only`；store 层同样拒绝（覆盖
   optimize/apply 等其它正文写路径，未捕获的 `ResumeLibraryError` 由统一的
   异常处理器映射为同形状错误体）。如需改正文，编辑源主简历或另存为普通主
   简历/解绑。
5. **规则只作配置**：`project_rules` 最多 3 条、有序，持久化在
   `project_rules_json`；仅用于版本配置/展示，永不参与同步渲染、不进入 LLM
   提示、allowlist、provenance 或事实源。同步永不改写 `project_rules_json`、
   `selected_projects_json`（除显式 PATCH）、direction 或 source。
6. **确定性本地同步**：`sync_mode` = `auto|manual|paused`（默认 `auto`）。
   同步复用 `resume_optimize.extract_project_modules()` 的确定性解析（不调用
   LLM、不联网、不依赖 `profile_json`），以「章节 + 条目原文」的内容哈希
   `project_key` 寻址。非项目章节逐字继承源文本；项目条目按
   `selected_projects_json` 顺序逐字输出，空选择整份继承；含所选条目的章节
   才重写（未命中的章节原样保留，避免误删工作经历等无关章节），无项目章节时
   整份继承并返回 `warning=projects_unparsed`。仅当生成正文与当前 variant 正文
   不同才追加版本；重复 sync 幂等。源保存（PATCH）或回滚成功后，auto
   variants 立即同步，manual/paused 标 `stale` 等待手动 `POST /sync`；
   同步失败保留最后成功版本并置 `error`，不影响源保存成功。选中键在源新版
   中无法匹配时置 `needs_review`，保留旧选择与旧正文，不做相似项猜测。
7. **源删除/解绑**：源被活跃 variant 引用时 `DELETE /api/master-resumes/{id}`
   返回 409 `source_in_use`（`fields.variant_ids` 列出引用方）。`detach-source`
   清空来源并置 `source_missing`，保留最后成功正文与历史；`rebind-source`
   为显式接口，键未匹配时保持 `needs_review`。`DELETE /api/resume-variants/{id}`
   与对 variant 调用 `DELETE /api/master-resumes/{id}` 均为软归档，不删除源
   主简历或版本历史。
8. **工作台钉住运行版本**：`library_jobs` migration 51 新增
   `workbench_resume_version INTEGER`（旧行 NULL 兼容）。运行开始即记录所读
   `current_version`，采纳 diff 时按该版本读取正文，不在运行中途改用源同步
   产生的新版本；旧任务行（NULL）首次采纳时回退当前版本并写回指针。
9. **候选集与方向词表边界**：`GET /api/master-resumes` 默认仍只返回
   canonical 主简历；`include_variants=true` 或 `/api/resume-variants` 才向
   工作台/版本库暴露 variant。定向版本不自动进入 ADR-0065 的 resume×job
   排序/embedding 候选集；不修改 ADR-0071 的固定方向词表与 classifier；
   Final Draft（ADR-0066）的版本表与投递快照不变。
10. **API 与租户隔离**：新增 `/api/resume-directions`（GET/POST、PATCH/DELETE
    `{direction_id}`、PUT `/order`）、`/api/resume-variants`（GET/POST、
    GET/PATCH/DELETE `{variant_id}`、`/sync`、`/rebind-source`、
    `/detach-source`）与 `GET /api/master-resumes/{resume_id}/projects`。
    全部 tenant-scoped，跨租户统一 404；错误体沿用
    `{"detail":{"code","reason","fields?},"request_id"}`。方向名在租户内
    active 集合按 trim + NFKC + casefold 归一唯一。
11. **UI**：简历中心版本库改为 API 驱动：空态（模板/自定义方向 + 去创建或
    上传主简历）、方向管理（新增/改名/说明/归档/上下移按钮，键盘可达）、创建
    与编辑向导弹窗（方向 → 显式选来源主简历并显示 vN → 加载可继承项目 →
    最多 3 个项目按序或全部 → 最多 3 条规则 → 同步方式）、卡片状态
    （current/stale/needs_review/source_missing/error）、打开内容与历史/编辑
    配置/立即同步/更换来源/解除来源/归档。variant 详情页正文区只读并说明
    来源。工作台底稿下拉分「主简历 / 定向版本」两组；stale 时显示提示与
    「同步到最新」按钮，运行仍使用已保存版本，不静默换底稿。

## 备选与取舍

- **只保留前端四类 + 正则同步**：无法持久化自定义方向、规则与同步状态，
  每次渲染都依赖启发式猜测，已否。
- **把 variant 存成独立正文表**：会绕开既有版本历史、导出来源与工作台读取
  链路；复用 `master_resumes` 承载体使 `resume_versions` 历史与回滚天然可用，
  改动面更小。
- **variant 正文可手改并三方合并**：与「不编造 / 单一事实源」冲突且合并语义
  复杂，v1 明确禁止，后续若要支持另开 ADR。
- **自动同步写入 variant 版本并立即进入排序候选集**：会让自定义方向污染
  ADR-0065 的候选语义，故 v1 明确隔离。

## 后果

- 既有主简历/版本历史零迁移风险；新增两张表和 `library_jobs` 一列。
- 同步完全本地、确定性、幂等，可在断网与无 LLM 配置下工作；`project_rules`
  是纯配置，不影响对齐与真实性检查。
- 打开/关闭同步状态需要显式在 UI 解释；`stale`/`needs_review`/`source_missing`
  均有可读文案与安全操作。
- 增加 `resume-library.js` 前端模块与一组 API/存储/前端/E2E 测试；OpenAPI
  current 与 incremental manifest 记录新增路径与 schema（v1 golden 不变）。

## 验证

见 `plans/RA-RESUME-LIB-1.md` §8–§9：存储/迁移/领域/API/前端 DOM/E2E、
OpenAPI/契约、ruff、modgraph、imports-check、css_budget、全量 pytest
（coverage ≥85%）与 1280×800 / 390px 截图检查。
