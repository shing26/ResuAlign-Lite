# ResuAlign 证据台账

> 一句话规则：**每个数字一行，读数 · 口径 · 复现命令 · 判据 · 达标否。**
> 判据缺失的一律写「记录值（无判据）」——记录不等于达标。
>
> 正式性能环境是 **GitHub Actions Ubuntu**；本机 Windows 数字只作交叉验证，
> 分表记录、不与 CI 混表（ADR-0054 决定 1）。

## 测试与覆盖率

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 1179 passed / 7 skipped | `main@7b17607` 全量 pytest（固定快照，2026-09-25） | `PYTHONPATH=src python -m pytest tests/ -q` | 退出码 0 | ✅ |
| 1282 passed / 7 skipped | `codex/llm-tuning-2026-10-08@48e2eb3` 全量 pytest（2026-10-20） | `$env:PYTHONPATH='src'; python -m pytest tests/ -q` | 退出码 0 | ✅ |
| 89.18% line coverage | `--cov=resualign` | `PYTHONPATH=src python -m pytest --cov=resualign --cov-fail-under=85 tests/` | ≥85% | ✅ |
| 553 passed | 前端 + 扩展 node:test | `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs` | 退出码 0 | ✅ |
| 562 passed | 前端 node:test（2026-10-20） | `node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs` | 退出码 0 | ✅ |
| 7 passed | Playwright E2E（假 LLM，自启自停） | `PYTHONPATH=src python -m pytest tests/e2e -q --e2e` | 退出码 0 | ✅ |
| 1186 collected | tests/ 分层后的收集数 | `PYTHONPATH=src python -m pytest tests/ --collect-only -q` | 与用例数一致 | ✅ |

> CI 的 JUnit XML / coverage XML artifact 是**持续事实源**；上表是一次带日期与
> 命令的历史快照。

## 超时与熔断（B3）

装置：`benchmarks/degradation_benchmark.py` 起两个本地 OpenAI 兼容上游（主节点
持续 503、备用节点健康），真实走 `OpenAIClient → role_router → LLMNodeStore`，
零外部模型与凭据。

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 5/5 trial 通过 | 每 trial 独立库 + 独立上游 | `PYTHONPATH=src python benchmarks/degradation_benchmark.py --trials 5` | 全部不变量成立 | ✅ |
| 计数失败序列 `[1,2,3]` | 连续计数失败 | 同上 | 恰第 3 次后 `auto_disabled=1` | ✅ |
| 熔断当次备用接管 | `fallback_used=true` | 同上 | 主节点禁用即回退 | ✅ |
| 禁用节点不再被调用 | 主节点请求数不再增长 | 同上 | 后续调用跳过 | ✅ |
| 恢复耗时 p50 = 625 ms | Windows 交叉验证（非门禁） | 同上 | 成功探测后 `auto_disabled=0` | ✅ |
| 阈值 = 3 次 | `llm_nodes` 迁移 5 | `PYTHONPATH=src python -m pytest tests/engine/test_llm_node_breaker.py -q` | 语义契约 | ✅ |

## 角色级超时校准（P4）

装置：`benchmarks/role_latency_benchmark.py` 读取配置节点后复制到临时
`LLMNodeStore`，走真实 `role_router` 测量每角色 p50/p95/p99；不修改正式
breaker 状态，不进入 CI 门禁。

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 120B p95：diagnose 5.888 s / profiler 2.656 s / gap 4.104 s / editor 3.987 s / evaluator 2.632 s | `nvidia/nemotron-3-super-120b-a12b`，每角色 5 次，`d2f43fa` | `PYTHONPATH=src python benchmarks\role_latency_benchmark.py --samples 5 --json-out role-latency.json` | 5/5 成功且 p95 < 当前 timeout | ✅ |
| 当前 timeout：45/75/60/150/60 s | #165 / ADR-0062；editor 90→150，其余角色不变 | `PYTHONPATH=src python -m pytest tests/api/test_r4_aie_guardrails.py tests/api/test_settings_routes.py -q` | 与运行时 API 一致且 env 可覆盖 | ✅ |
| 3×3：3/9 succeeded / 1/9 usable | `nvidia/nemotron-3-super-120b-a12b`，同一 3 份 JD，隔离数据目录 | `$env:P0_SAMPLES='3'; python .scratch\p0_159_samples.py` | 记录值（质量线未达标） | ❌（信号线） |
| Reolink #3 整轮 193.9s，编辑器 170.4s / 2 POST | 同一轮隔离运行，`attempts=2` | 同上；原始 `.scratch/p0-159-samples/results.json` | 单 POST ≤150s 且 0 deadline | ✅（墙钟线） |
| #165 后 0 次 infrastructure error / deadline | 3×3 真实样本，evaluator 仍可拦截产出 | 同上 | 0 次基础设施错误 | ✅ |

## 性能与容量（B6）

装置：`benchmarks/capacity_benchmark.py` 独立 uvicorn 子进程 + 临时
`RESUALIGN_DATA_DIR`，固定负载 50% `POST /api/quick-eval` / 25% `GET /api/jobs`
/ 25% `GET /health`，无真实 LLM。并发档 `1,2,4,8,16,32`，每档 200 请求 ×3 取中位数。

**正式基线（CI Ubuntu，写入 `benchmarks/baselines/capacity-ci.json`）**

| 并发 | QPS | P50 (ms) | P95 (ms) | P99 (ms) | 错误 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 47.0 | 27.58 | 29.00 | 32.10 | 0 |
| 2 | 90.5 | 28.07 | 30.54 | 32.96 | 0 |
| 4 | 121.2 | 40.85 | 48.96 | 52.77 | 0 |
| 8 | 122.2 | 75.38 | 115.37 | 130.14 | 0 |
| 16 | 118.1 | 150.59 | 231.53 | 251.56 | 0 |
| 32 | 120.5 | 272.82 | 447.66 | 480.28 | 0 |

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 拐点 = 并发 8 | QPS 增幅首次 < 20% | `PYTHONPATH=src python benchmarks/capacity_benchmark.py --check-baseline` | 曲线进入平台 | ✅ |
| 全档错误率 0 | 5xx / 连接失败计数 | 同上 | 必须为 0 | ✅ |
| P50 ≤ P95 ≤ P99 | 分位数单调 | 同上 | 单调 | ✅ |
| 同档 QPS ≥ 基线 50% | 与提交基线比 | 同上 | ≥50% | ✅ |
| P99 ≤ max(2×基线, 基线+100ms) | 与提交基线比 | 同上 | 不超阈 | ✅ |

> 基线只能由显式 `--update-baseline` 更新，阈值不因一次失败静默放宽。
> 本机 Windows 交叉验证拐点抖动为 `2 / 16 / 16`，QPS 与 P99 明显高于 CI，
> 符合「正式数字只取 CI」。

### 职位大厅首屏（ADR-0070，Windows 交叉验证）

装置：本机真实库（432 条岗位）+ `uvicorn 127.0.0.1:8000`（修复轮 PID
40416，2026-11-20 15:16:28 启动，晚于 `jobs.py` 最后一次修改）；服务端
耗时用 Python `urllib` 连续 5 次，避免 `curl.exe` 进程启动开销；浏览器为
Playwright Chromium，390×844 / 1440×900。

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| full = 5,994,155 bytes / 2.39s | `GET /api/jobs?limit=500`，改造前基线 | 见下方脚本 | 记录值 | 记录 |
| summary = 1,111,717 bytes / 0.374s | 5 次 `GET /api/jobs?view=summary&limit=500` 中位（0.576 / 0.322 / 0.307 / 0.374 / 0.430） | 下方 urllib 脚本 | ≤1.5MB 且中位 ≤500ms | ✅ |
| 移动端首卡热态中位 984ms | 390×844，冷 1218ms；热态 984 / 1010 / 527ms | Playwright `#/jobs` → `[data-jh-card]` | ≤1.5s | ✅ |
| 桌面首卡热态中位 1123ms | 1440×900，冷 1217ms；热态 995 / 1150 / 1123ms | 同上 | ≤1.5s | ✅ |
| 详情请求 1 次；后退/前进 0 新增 | 点第 3 张卡 → 后退 → 前进 | 同上，统计 `/api/jobs/{id}` 与 `/api/jobs?` 请求 | 点击 +1、后退/前进 0 | ✅ |
| 页面级可见正文 0 处 <4.5 | 390×844 / 1440×900，`aria-hidden` 装饰除外；含顶栏搜索占位与侧栏品牌/状态文字 | `.scratch/fix-round-probe.py` | 0 violations | ✅ |
| 预分析按钮 48 且真实 POST 1 次 | summary 列表下按钮文案「一键预分析（48）」；确认后拦截到 1 次 POST | 同上，路由拦截 `POST /api/jobs/preanalyze-pending` | 数量 >0 且不发前端短路 | ✅ |
| QA 狗食走查 0 findings | 空库/岗位/工作台/看板/移动端 22 个用例 | `PYTHONPATH=src python scripts/qa_dogfooder.py` | findings = 0 | ✅ |

```powershell
$env:PYTHONPATH='D:\ResuAlign-Lite\src'
@'
import time, urllib.request
for i in range(5):
    t = time.perf_counter()
    with urllib.request.urlopen(
        'http://127.0.0.1:8000/api/jobs?view=summary&limit=500'
    ) as r:
        body = r.read()
    print(len(body), round(time.perf_counter() - t, 3))
'@ | python -
```

## 可部署与复现（B11）

装置：`benchmarks/cold_start_benchmark.py` 分三层记录，互不混表。

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 原生 5/5 ok，p50 616.8 ms / p95 1260.9 ms | CI Ubuntu，全新进程 + 临时数据目录 | `PYTHONPATH=src python benchmarks/cold_start_benchmark.py --trials 5 --check-baseline` | 5/5 且 p95 进基线 | ✅ |
| 镜像构建 13.6 s | `docker build --no-cache` | 同上 | 只记录、不门禁 | 记录值（无判据） |
| 空卷容器启动 808.5 ms | `docker run` → `/health` 200 | 同上 | 进提交基线，按 `max(2×基线, 基线+5000ms)` 门禁 | ✅ |
| 容器 UID = 1000 | 非 root | 同上 | 必须为 1000 | ✅ |
| 原生 Windows p50 3172 ms | 交叉验证（非门禁） | 同上 | 单列、不混表 | 记录值（无判据） |

> 部署短板：`requirements.txt` 曾缺 `cryptography`（仅 `pyproject.toml` 有），
> 导致容器 `import resualign.api` 即 `ModuleNotFoundError`。已补依赖，纯修复无行为变更。

## 可观测性

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 错误体全 JSON + `request_id` | #100 错误契约 | `PYTHONPATH=src python -m pytest tests/api/test_error_contract.py -q` | 形状锁定 | ✅ |
| request_id 贯穿 job/llm 日志 | #101，`jobs` 迁移 3 | `PYTHONPATH=src python -m pytest tests/observability/test_request_id_flow.py -q` | 同一 id | ✅ |
| watchdog 1800s | #102，`RESUALIGN_JOB_MAX_RUNTIME_S` | `PYTHONPATH=src python -m pytest tests/api/test_watchdog.py -q` | 超时翻 failed | ✅ |
| 熔断阈值 3 | #103，`llm_nodes` 迁移 5 | `PYTHONPATH=src python -m pytest tests/api/test_llm_node_breaker.py -q` | 语义契约 | ✅ |

## 数据一致性与并发

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| WAL 并发 0 失败 | 多线程写同一 store | `PYTHONPATH=src python -m pytest tests/storage/test_wal_concurrency.py -q` | 无错误 | ✅ |
| 租户隔离互不相交 | 8 线程并发 | `PYTHONPATH=src python -m pytest tests/api/test_concurrency_tenant.py -q` | id 不相交 | ✅ |
| 备份一致性 | 在线备份，服务可运行 | `powershell -File scripts\backup.ps1` | 恢复演练通过 | ✅ |

## 项目评分

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 79/81（97.53%） | 《项目开发判断标准-三维度评分体系-20260920》，后端表，基线 `c7e3caf` | `python D:\WorkBuddyData\项目评估结果\_tools\score.py` | P0 全 ≥2 | ✅ 合格 · 优秀 |
| B3/B6/B9/B11 各 3 分 | ADR-0054 补齐后重评分（20260928-后端-431790b9） | 同上 | 四项跃迁 | ✅ |
| B10 = 2 分 | 主动取舍，不为评分改设计 | 同上 | 接受 | 记录值（接受取舍） |

## 探针与分发（未达标）

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 四渠道 0/4 | ADR-0042 决定 1 的四条 outreach | `gh api repos/shing26/truetailor` | 全发出 = 时钟起点 | ❌ `dist_not_executed` |
| discussions 1 / comments 0 / 0★ | truetailor 曝光侧 | `gh api graphql -f query='{repository(owner:"shing26",name:"truetailor"){discussions{totalCount}}}'` | 探针线 ≥5 例非作者首跑 | ❌ PENDING |
| 自用线 1/3 合格例 | 合格例取证 JSONL | `round`/`trigger`/`chain`/`resume_sha256` | ≥3 例 | ❌ 需 2 例 |

> 这三行是**未达标**，如实登记，不通过改口径或阈值刷绿。

## 简历 × 岗位排序（ADR-0065，政策标签）

标注来源：**作者 2026-10-27 口述政策**（族级规则），非逐条人工——读作「政策一致性」，
不读作投递意愿。方法与局限见 `docs/reports/resume-ranking-policy-eval-2026-10-27.md`。
依赖本地 `data/jobs.db`，下列命令需先跑 `python benchmarks/make_policy_labels.py`。

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| P@10 0.800 vs 0.200（+60.0 pp，简历 A） | balanced 集 35 正 / 35 负，bge-m3 1024d | `python benchmarks/resume_ranking_benchmark.py --labels .scratch/ranking-a1/labels-policy-balanced.json --embedder ollama` | ≥ +10 pp | ✅（政策口径） |
| P@10 0.900 vs 0.400（+50.0 pp，简历 B） | 同上 | 同上 | ≥ +10 pp | ✅（政策口径） |
| P@10 1.000 vs 0.600（A）/ 1.000 vs 1.000（B） | full 集 198 正 / 35 负（85% 正例，饱和） | `--labels .scratch/ranking-a1/labels-policy-full.json` | 交叉检查 | 记录值（判据在 balanced 集） |
| 排序路径 6–14 ms；建库 341–455 ms/doc | 本机 Windows，bge-m3 CPU | 同上 | 排序 p95 < 300 ms | ✅（建库走后台任务） |

## 复现总入口

## app 自用闭环（ADR-0059）

### 2026-12-08 隔离实例跑批：P0 通过（3/3）

装置：隔离目录 `D:\ResuAlign-Lite\.scratch\p0-2026-12-08` + 隔离实例
`127.0.0.1:8003`（personal mode，`RESUALIGN_RESUME_RANKING=0`，独立 data/logs）；
模型 `deepseek-v4-flash`，prompt `engine:diag:v3;profiler:v2;gap:v4;tailor:v5;eval:v3`；
冻结主简历 sha256 `A0DFDA2AFA6249AB965F317B0D73CE15F58B0C65230C1F8351EAA717F0E0747F`。
**P0 已于 2026-12-08 隔离实例跑批通过（3/3）**：2026-12-07/08 #168 记录 P0 PASS，
owner 2026-12-18 承认并回写口径；#159 是否关闭由 owner 另拍。

| 读数 | 口径 | 复现命令 | 判据 | 达标否 |
| --- | --- | --- | --- | --- |
| 采纳+定稿 3/3 | 3 份真实投递 JD 各 ≥1 采纳且 `final_draft_version ≥ 1`（定稿版本 v2 / v1 / v1） | 见下方只读核对命令与 `evidence/2026-12-08-report.md` | 3/3 | ✅ |
| 导出 3/3 | 3 份均导出 PDF 并落盘，sha256 见下表 | `Get-FileHash -Algorithm SHA256`（见下） | 3/3（≥2 即过线） | ✅ |
| 投递记录 3/3 | 3 份均 `status=applied` 且 `applied_at` 非空（腾讯实际投递日 2026-09-19，补录于 2026-12-08；另两份 2026-12-08） | 见下方只读核对命令与 `evidence/runs.csv` | 3/3（≥2 即过线） | ✅ |

| # | 公司 · 岗位 | job_id | 实际投递日 | usable / invalid | 终态 | 定稿 | 导出文件 | 投递记录日期 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 腾讯 · 后台开发 | `0202402e86d0447581129b3a65036c4b` | 2026-09-19（补录 2026-12-08） | 2 / 0 | succeeded | v2 | `后台开发.pdf` | 2026-09-19 |
| 2 | 深圳精益云 · AI开发实习生 | `3e2e94bd12894105b32029eb5f927853` | 2026-12-08 | 2 / 0 | succeeded | v1 | `AI开发实习生.pdf` | 2026-12-08 |
| 3 | 道旅（Dida） · 后端开发工程师 | `ca9db5da41e84014b134f82e5b84b7ad` | 2026-12-08 | 2 / 1 | succeeded | v1 | `后端开发工程师.pdf` | 2026-12-08 |

环境事件（1 次 `env_blocked`，重跑 1 次）：2026-12-08 02:45 首次对齐被 422
「余额不足」拒绝（上游 402；首份在排队阶段即被拒，0 次模型调用），按 runbook §4
记 `env_blocked`，不计入产品结论；02:46 节点测试 `ok=false / status=http_402`。
作者充值后于 02:54 重跑 1 次（§5 允许 ≤2 次），3 份均 succeeded。总环境阻塞 1 次、
有效运行 3 次。

`scripts/p0_evidence.py --check-only` 引用输出（`mode=ro`，不写库、不联网、不调 LLM）：
`jobs: 3 | succeeded: 3 | failed: 0`；`usable>=1: 3`；`final_draft saved: 3`；
`applied: 3`。`evidence/runs.csv` 是脚本采集的运行表（人工列留空；人工采纳/导出/
投递结果见 `evidence/2026-12-08-report.md` 与 `evidence/evidence-index.md`）。

| 证据文件（隔离目录内） | 类型 | 字节数 | SHA-256 |
| --- | --- | ---: | --- |
| `AI开发实习生.pdf` | export-pdf | 343744 | `a651610e03314e71db23a250e4690f54818013cb3c76d5fe2134c7da2983b5b6` |
| `后台开发.pdf` | export-pdf | 342622 | `678421cd44e2707519e68fdef749df9eadcf7cb5b67147c0c4d35dd488520e9e` |
| `后端开发工程师.pdf` | export-pdf | 346224 | `59262ea35aa6eaf4c3e8def9feb664ea0941715cc726d2957c34aacbba66e021` |
| `evidence/runs.csv` | evidence-table | — | `74f3e0fd79f5ebe47b1b272df9d2e857388987e24b47abb11269ab0d7ab6806e` |

三份 PDF 的 SHA-256 取自 `evidence/evidence-index.md`；`runs.csv` 为 CLI
`sha256sum` 实测值。隔离目录为本地证据（不入库）；入库报告：
`docs/reports/app-self-use-2026-12-08.md`。

只读复现（不写库、不启动服务、不调用 LLM；隔离目录为本地路径）：

```powershell
python scripts\p0_evidence.py --db D:\ResuAlign-Lite\.scratch\p0-2026-12-08\data\jobs.db --tenant local --check-only
Get-FileHash -Algorithm SHA256 D:\ResuAlign-Lite\.scratch\p0-2026-12-08\AI开发实习生.pdf, D:\ResuAlign-Lite\.scratch\p0-2026-12-08\后台开发.pdf, D:\ResuAlign-Lite\.scratch\p0-2026-12-08\后端开发工程师.pdf, D:\ResuAlign-Lite\.scratch\p0-2026-12-08\evidence\runs.csv
```

### 2026-11-21 跑批复核（历史记录，已由 2026-12-08 通过结果取代）

> 本节保留 2026-11-21 / 2026-11-25 的历史复核记录，不作为当前通过依据；历史
> provisional 3×3 与未投递 JD 不冒充通过。

装置：`nvidia/nemotron-3-ultra-550b-a55b`（探活 3.1s）+ 服务 `127.0.0.1:8000`。
**判据只看作者真实投递过的 JD**；2026-11-25 复核后正式样本为 **1/3**（历史值）。

| 读数 | 口径 | 判据 | 计入 P0 |
| --- | --- | --- | --- |
| 腾讯 `bcb5d7bb`：usable 3 / 采纳 3 / 定稿 v4 / 导出 | 换 Java 主简历 + fine 后重跑；库内 `applied` · 2026-09-19 | 采纳 ≥1 + 定稿 | ✅ 正式样本 |
| Dida `c132fa2c`：usable 1 / 采纳 1 / 定稿 v1 / 导出 | 库内 `draft` / `applied_at=null`，作者两次确认未投递 | 同上 | ❌ 技术旁证 |
| Reolink `76e52224`：usable 3 / 采纳 1 / 定稿 v1 / 导出 | 同上 | 同上 | ❌ 技术旁证 |
| 多行采纳 P1 修复 | 编辑器把 `\n` 折叠为空格致 `accepted_count=0`；`_apply_diffs` 空白容错回退；契约 `plans/adopt-multiline-diffs-2026-11-21.md`，Verifier ACCEPT（98 passed，复跑 accept=3） | 采纳真实落地 | ✅ 独立于判据 |

另两条方法偏差已登记在报告：agent 脚本代点（runbook 规定「代点等于自证」），
以及 `evidence.jsonl` 的 `final_draft_version` 取值为 `null`（保存路由返回键是
`version`）。

逐阶段证据：`.scratch/selfuse-20261121/evidence.jsonl`；导出件
`export-{tencent,dida,reolink}.md`。
报告：`docs/reports/app-self-use-3jd-2026-11-21.md`。

## 复现总入口

```powershell
$env:PYTHONPATH = "D:\ResuAlign-Lite\src"

# 测试与覆盖率
python -m pytest tests/ -q
python -m pytest --cov=resualign --cov-fail-under=85 tests/
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
python -m pytest tests/e2e -q --e2e

# 三类 benchmark 门禁
python benchmarks\degradation_benchmark.py --trials 5
python benchmarks\capacity_benchmark.py --check-baseline
python benchmarks\cold_start_benchmark.py --trials 5 --check-baseline
```

CI（`.github/workflows/ci.yml`）四阶段复跑同一组命令；JUnit/coverage artifact
是持续事实源。
