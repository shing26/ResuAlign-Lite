# app 自用线：2026-12-07/08 P0 隔离实例跑批通过（3/3）

- **结论**：P0 通过（PASS）。2026-12-08 在隔离实例用 3 份作者真实投递过的不同 JD
  跑批，采纳+定稿 3/3、导出 3/3、投递记录 3/3。2026-12-07/08 issue #168 记录
  P0 PASS，owner 于 2026-12-18 承认并回写文档口径。#159 是否关闭由 owner 另拍，
  本报告不主张关单。
- **装置**：隔离目录 `D:\ResuAlign-Lite\.scratch\p0-2026-12-08` + 隔离实例
  `127.0.0.1:8003`（personal mode，`RESUALIGN_RESUME_RANKING=0`，独立 data/logs）；
  模型 `deepseek-v4-flash`，prompt
  `engine:diag:v3;profiler:v2;gap:v4;tailor:v5;eval:v3`。
- **输入**：冻结主简历 sha256
  `A0DFDA2AFA6249AB965F317B0D73CE15F58B0C65230C1F8351EAA717F0E0747F`；
  3 份真实投递 JD 的摘要见下表。本报告不含 JD 正文、简历正文、个人身份信息或
  任何密钥；原始输入与日志只保留在本地隔离目录，不入库。

## 运行摘要

| # | job_id | 公司 · 岗位 | 实际投递日 | 运行时间（2026-12-08） | usable / invalid | 终态 | 定稿 | 导出文件 | 投递记录 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `0202402e86d0447581129b3a65036c4b` | 腾讯 · 后台开发 | 2026-09-19（补录于 2026-12-08） | 02:54:45–02:54:55 | 2 / 0 | succeeded | v2 | `后台开发.pdf` | `applied` · 2026-09-19 |
| 2 | `3e2e94bd12894105b32029eb5f927853` | 深圳精益云 · AI开发实习生 | 2026-12-08 | 02:54:55–02:55:00 | 2 / 0 | succeeded | v1 | `AI开发实习生.pdf` | `applied` · 2026-12-08 |
| 3 | `ca9db5da41e84014b134f82e5b84b7ad` | 道旅（Dida） · 后端开发工程师 | 2026-12-08 | 02:55:00–02:55:08 | 2 / 1 | succeeded | v1 | `后端开发工程师.pdf` | `applied` · 2026-12-08 |

## 3/3 判据逐项（runbook §4 预注册口径）

| 判据项 | 口径 | 结果 | 判定 |
| --- | --- | --- | --- |
| 采纳+定稿 | 每份 ≥1 条采纳并保存定稿，`final_draft_version ≥ 1` | **3/3**（腾讯 v2、深圳精益云 v1、道旅 v1） | ✅ |
| 导出 | 导出成功并落盘，记 sha256 | **3/3**（三份 PDF，哈希见下） | ✅ |
| 投递记录 | `status=applied` 且 `applied_at` 非空 | **3/3**（腾讯 2026-09-19，另两份 2026-12-08） | ✅ |

三条判据均满足，且通过线要求为「3/3 份 ≥1 采纳 + 定稿；且 ≥2 份导出或记录投递」，
故本轮判定 **通过（PASS）**。本报告不把「可用建议」写成「采纳」；判定依据为运行
终态、定稿版本、导出文件哈希与投递记录。

## 环境事件：1 次 402 `env_blocked`，重跑 1 次

- 2026-12-08 02:45 首次对齐在排队阶段被 422「余额不足」拒绝（上游 DeepSeek 402，
  首份即停，0 次模型调用），按 runbook §4 记 `env_blocked`，不计入产品结论。
- 2026-12-08 02:46 节点测试 `ok=false`、`status=http_402`、`latency_ms≈563`。
- 作者充值后于 02:54 重跑 **1 次**（§5 允许 ≤2 次），3 份均 succeeded。
  总环境阻塞 1 次、有效运行 3 次。

## 证据路径与 SHA-256

隔离目录：`D:\ResuAlign-Lite\.scratch\p0-2026-12-08`（本地，不入库）。

- 运行报告：`evidence/2026-12-08-report.md`
- 环境事件记录：`evidence/2026-12-08-env-blocked.md`
- 证据索引：`evidence/evidence-index.md`
- 脚本采集运行表：`evidence/runs.csv`
- 隔离数据库：`data/jobs.db`
- 入库报告：`docs/reports/app-self-use-2026-12-08.md`

| 文件（隔离目录内） | 类型 | 字节数 | SHA-256 |
| --- | --- | ---: | --- |
| `AI开发实习生.pdf` | export-pdf | 343744 | `a651610e03314e71db23a250e4690f54818013cb3c76d5fe2134c7da2983b5b6` |
| `后台开发.pdf` | export-pdf | 342622 | `678421cd44e2707519e68fdef749df9eadcf7cb5b67147c0c4d35dd488520e9e` |
| `后端开发工程师.pdf` | export-pdf | 346224 | `59262ea35aa6eaf4c3e8def9feb664ea0941715cc726d2957c34aacbba66e021` |
| `evidence/runs.csv` | evidence-table | — | `74f3e0fd79f5ebe47b1b272df9d2e857388987e24b47abb11269ab0d7ab6806e` |

三份 PDF 的 SHA-256 以上表为准，与 `evidence/evidence-index.md` 记录一致；
`runs.csv` 哈希为 CLI `sha256sum` 实测值。

`scripts/p0_evidence.py --check-only` 引用输出（`mode=ro`，不写库、不联网、
不调 LLM）：`jobs: 3 | succeeded: 3 | failed: 0`；`usable>=1: 3`；
`final_draft saved: 3`；`applied: 3`。

`evidence/runs.csv` 由只读脚本生成自动列，人工列（采纳/导出/投递）留空；人工
采纳、导出与投递记录结果分别见 `evidence/2026-12-08-report.md` 与
`evidence/evidence-index.md`。

## 历史材料不冒充通过

2026-10-19、2026-10-20 与 2026-11-21 的 provisional / 1/3 复核均为历史记录，
本报告未改写这些历史报告。2026-11-21 跑批中的未投递 Dida / Reolink 与脚本代点
不计入本轮；历史 provisional 3×3 不冒充通过。本轮 3 个 job_id 是隔离实例中
3 份作者真实投递过的不同 JD 的独立输入。

## 只读复现

```powershell
# 只读核对隔离库（mode=ro；不写库、不联网、不调 LLM）
python scripts\p0_evidence.py --db D:\ResuAlign-Lite\.scratch\p0-2026-12-08\data\jobs.db --tenant local --check-only

# 校验三份导出 PDF 与 runs.csv 哈希
Get-FileHash -Algorithm SHA256 D:\ResuAlign-Lite\.scratch\p0-2026-12-08\AI开发实习生.pdf, D:\ResuAlign-Lite\.scratch\p0-2026-12-08\后台开发.pdf, D:\ResuAlign-Lite\.scratch\p0-2026-12-08\后端开发工程师.pdf, D:\ResuAlign-Lite\.scratch\p0-2026-12-08\evidence\runs.csv
```

本报告仅同步文档真值，不改变任何运行时行为；新工作台 feature flag 状态与默认值
以仓库既有事实为准，本报告不做变更。
