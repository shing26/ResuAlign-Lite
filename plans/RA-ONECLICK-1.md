# RA-ONECLICK-1 — ResuAlign 一键本地部署（bootstrap）

- Item: 275 · Run: `run_4750a1ee3675` · Baseline: `main@19ec16c`
- Worktree: `D:/orca/workspaces/ResuAlign-Lite/raoc-oneclick-1` · Branch: `shing26/raoc-oneclick-1`
- 本计划在**任何实现编辑之前**冻结；实现方不自行裁决验收（Codex 独立验证 + 人审签收，本仓 AGENTS.md 链路规则）。

## 1. Allowed paths（精确字面清单）

本批次仅允许修改/新增以下文件：

- `bootstrap.py`（仓库根，纯 Python 标准库）
- `compose.yaml`（现有 compose 文件）
- `start.ps1`
- `start.sh`
- `README.md`
- `tests/test_bootstrap.py`（bootstrap 专属测试，位于仓库测试目录根层 = 主 pytest 套件）
- `plans/RA-ONECLICK-1.md`
- `.gitignore`（owner-authorized on 2026-12-27；仅允许追加 `.venv/`）

`.github/workflows/ci.yml` **不需要改动**：CI Stage 1 的 `testpaths=["tests"]`
自动发现新增的 `tests/test_bootstrap.py`，ruff gate 已覆盖 `tests/`。若实现需要
清单外的路径，停止并上报范围扩展，不擅自编辑。

**2026-12-27 owner-authorized scope amendment**：Shing 授权将 `.gitignore`
加入本批次范围，且仅追加 `.venv/` 以忽略 bootstrap 创建的本地环境目录；
原冻结验收标准不变，上述 `.gitignore`/`.venv` 残余风险记录由本条取代。

## 2. Acceptance criteria（原样复制，不弱化）

- Clean Windows temporary clone with no `.venv`, `.env`, or data: one command reaches `/health` 200 and the homepage opens; record elapsed time and full output.
- Second run reuses the venv and preserves an edited `.env`.
- With port 8000 occupied, the CLI reports the conflict and an exact `--port` remedy; the same command with `--port <n>` succeeds.
- `--check` reports correctly both before and after initialization.
- Targeted bootstrap tests and the existing full CI-equivalent suite are green; PR CI is green.
- All three README command lines match actual CLI arguments verbatim.

## 3. Verification commands（冻结）

本机环境：Windows、Python 3.11.9（Anaconda）、pytest 9.1.1 + pytest-xdist + ruff 0.16.7 已装；
`py` launcher 与 `node` **不在 PATH**（`py -3` 路径由 CI/具备 launcher 的 Windows 主机覆盖；
前端测试由 PR CI Stage 1 覆盖）。

目标测试与全量验证命令：

- 目标测试：`python -m pytest tests/test_bootstrap.py -q`
- CI 等价目标测试：`PYTHONPATH=src python -m pytest tests/test_bootstrap.py -q`
- 后端全量（仓库回归基线命令）：`PYTHONPATH=src python -m pytest tests/ -q`
- CI Stage 1 等价（并行 + 覆盖率门禁 85%）：`python -m pytest -n auto --cov=resualign --cov-report=term-missing --cov-report=xml --cov-fail-under=85 --junitxml=test-results.xml tests/`
- Lint 门禁：`python -m ruff check src/ tests/ benchmarks/ run.py`
- 分层棘轮：`PYTHONPATH=src python -m resualign.tools.modgraph --check`
- README 图同步：`PYTHONPATH=src python scripts/make_readme_figures.py --check`
- 前端（本机无 node，PR CI 覆盖）：`node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs`
- 其余 CI 阶段（benchmark / playwright / cold-start / css-budget / visual）由 PR CI 覆盖。

Windows 临时克隆冒烟（临时目录 + 非默认端口，绝不触碰本仓 `.env`/`data`）：

1. `$smoke = Join-Path $env:TEMP ("raoc-smoke-" + [guid]::NewGuid().ToString("N"))`
2. `git clone --branch shing26/raoc-oneclick-1 --depth 1 https://github.com/shing26/ResuAlign-Lite.git $smoke`
3. 干净克隆首次启动：后台运行 `python bootstrap.py --init --start --port 8123 --no-open`
   （本机无 `py`；具备 launcher 的 Windows 主机等价单命令为 `py -3 bootstrap.py --init --start`），
   轮询 `http://127.0.0.1:8123/health` 至 200，再验证首页 `http://127.0.0.1:8123/` 返回 200；
   记录耗时与完整输出。
4. 二次运行：向 `.env` 追加一行编辑内容，再以 `--port 8124 --no-open` 运行，
   断言 venv 复用（输出 "already up to date"）且 `.env` 内容逐字节保留。
5. 端口占用：占用 8123 后运行 `--port 8123`，断言输出含 `--port <n>` 补救命令且非零退出；
   同一命令改用 `--port 8125` 成功。

## 4. Forbidden（边界）

- No demo workspace or synthetic-data mode; no SaaS/public deployment; no business logic or gate changes.
- No dependency additions; bootstrap is standard-library only.
- No merge, tag, publish, deploy, or model-channel change.（推分支与开 PR 是交付动作，不是 merge/tag/deploy）
- No data or `.env` changes to Shing's existing instance.
- No changing/deleting/weakening tests, skipping tests without recorded justification, or disabling lint/typecheck.
- No implementer self-acceptance or claim that Codex's independent verification is complete.
