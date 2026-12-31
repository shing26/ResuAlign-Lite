# ADR-0074：通用方向版本、导入归属确认与版本级策略预设

- 状态：已实现（2026-12-31，RA-GENERIC-1 / item 289）
- 关联：ADR-0071（岗位策略层）；ADR-0073（自定义方向与主简历同步）；
  ADR-0013（租户隔离）；ADR-0065（简历 × 岗位候选集）

## 背景

ADR-0073 已把固定四类方向换成租户自定义方向，但仍有几处默认值写死在
「求职者只有四类方向」的假设上：策略层把推荐项目数校正到 2/3；版本库
把项目上限写死为 3 且只露出三个选择框；导入解析后直接保存，没有归属确认；
没有绑定方向版本的主简历在列表中看不出「未分类」；旧文案仍叫「定向版本」
与「版本时间线」。这些默认值对非典型求职者（自定义方向、4 个项目、跳过
归属）会变成静默改写。

## 决策

1. **方向词表单一来源**：`strategy.DIRECTION_VOCABULARY` 是基础词表，
   `strategy.DIRECTION_TEMPLATES` 是四个可选模板。`GET
   /api/resume-directions/catalog` 同时输出基础词表、模板与当前租户自定义
   方向；前端模板选择器和策略 LLM 提示都读这份目录，不再各自维护列表。
   租户自定义方向作为扩展词表参与归一化，并进入策略缓存键。
2. **策略项目数 1–5**：`recommended_project_count` 接受 1–5，2/3 只作为推荐
   值；越界才降级并写风险说明。策略降级分类按「标题 > 职责 > 全文其他
   提及」加权，测试开发 JD 即使含 Python 也优先识别为测试开发；证据不足或
   最高分并列时保留全部并列候选并标注低置信度。
3. **版本级策略预设**：`resume_variants` 新增
   `strategy_presets_json TEXT NOT NULL DEFAULT '{}'`（migration 6，旧行
   不回填；fresh schema 同步加列）。四个布尔键
   `max_three_projects` / `dual_three_project` / `reorder_keeps_content` /
   `order_is_narrative` 缺省为 `true`（个人预设默认保留、可关闭）；写入只
   接受 JSON 布尔，读取时非法值按默认开启处理。预设随 variant 的
   `tenant_id` 隔离，不新增索引或唯一约束。关闭 `max_three_projects` 后
   该版本可选超过 3 个项目；开启时仍以 3 为上限，把已有 4+ 项目的版本由
   `false` 改回 `true` 会在 PATCH 返回 422 `invalid_project_selection`（不
   静默截断）。`dual_three_project` 约束跨项目分区的选择：最多两个分区、
   每分区最多 3 项（只在单一分区内选择时由 `max_three_projects` 约束）；
   关闭后取消分区/每区上限。`reorder_keeps_content` 关闭时同步渲染返回
   主简历原文，不重排也不裁剪项目；`order_is_narrative` 关闭时同一分区内
   按来源原始顺序输出，而非 `selected_projects` 的显式顺序。预设变更会
   触发 auto 版本重新同步，manual/paused 版本标记 `stale`。
4. **项目列表不截断**：版本编辑弹窗列出全部可继承项目，支持勾选与显式编号
   排序；卡片展示全部已选项目标题，不再只显示计数或隐藏列表。项目要点仍
   最多 3 条，只作配置展示。
5. **导入归属确认**：上传解析后先进入轻量确认步骤，显示租户活跃方向与
   关键词匹配理由（`POST /api/resume-directions/match` 的确定性预选）。
   预选只是建议，用户可多选、取消勾选、填写新方向、或跳过；跳过只创建
   canonical 主简历，不伪造方向归属。确认保存时先创建主简历，再为选中的
   每个方向创建 variant。
6. **未分类显式可见**：`GET /api/master-resumes` 与详情投影返回
   `unclassified`，定义为 canonical 主简历未被任何活跃 variant 作为
   `source_resume_id` 引用。列表卡与详情使用同一字段显示「未分类」，不按
   标题猜测方向。
7. **空态与文案**：无简历时隐藏 ATS、网申档案、浏览器扩展、油猴采集卡片，
   只保留导入/创建主操作与指引。方向 variant 统一称「方向版本」，主简历
   历史统一称「修订历史」；用户可见的「规则」改为「项目要点/配置」，避免
   把展示用配置误读为事实许可。

## 备选与取舍

- **继续把 2/3 个项目和 3 个项目上限写死**：实现简单，但会覆盖用户明确
  选择，且与「个人规则是可关闭预设」相矛盾，否决。
- **把预设存成配置表的通用键值对**：更灵活，但当前只有四个固定开关且随
  variant 生命周期读写；JSON 列避免为固定布尔集合新增第二张表。
- **导入时直接保存并后台猜测**：无法让用户纠正预选，也无法显式表达跳过；
  改为同步确认步骤。
- **把匹配理由交给 LLM 生成**：增加延迟与不可解释性；导入归属用确定性
  关键词匹配，理由必须引用命中的词。

## 后果

- 新增一列与 migration 6，旧 variant 读取为四个预设全开，无需 UPDATE；
  回滚可保留该列（SQLite 向后兼容）或恢复备份。
- 新增 `/api/resume-directions/catalog` 与 `/api/resume-directions/match`
  两条只读路由和 `strategy_presets` 字段，OpenAPI current 与 incremental
  manifest 同步更新；v1 golden 不变。
- 策略推荐、版本库默认值与 UI 文案不再假设只有四类方向；自定义方向、
  未分类简历和超过三个项目的版本均有一等状态。

## 验证

见 `plans/RA-GENERIC-1.md`：领域/API/迁移/前端 DOM/E2E/契约测试，三张
1280×800 合成数据截图（空态、导入归属确认、自定义方向版本区），以及
全量 pytest、ruff、modgraph、imports-check、css_budget 与 Node 测试。
