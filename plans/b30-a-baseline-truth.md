# B30-A README 测试基线真值刷新（冻结契约 v1.0）

- 日期：2026-12-19
- 状态：已冻结 v1.0（任务下发契约入仓副本）
- 基线：`shing26/ResuAlign-Lite` 远端 `main` = `69a863b2bd99e458ec0afd354de9e9c3fedfbdbc`（含 B29-A/B 两 PR）
- 分支：`shing26/b30-a-baseline-truth`（从 `69a863b` 出发）
- 背景：B29-A/B Verifier 两次记非阻断「README 测试基线快照过期」——README 写 1525 passed / 7 skipped、node:test 747（2026-12-09 快照），而 B29-B 后实测为 1588 passed / 7 skipped 与 750 passed。
- Owner 规则（2026-12-19）：优化要有度，交付物必须含可感效果（文档前后对比）。

## 交付物

1. 非 draft PR，分支从 `69a863b` 出发，建议名 `shing26/b30-a-baseline-truth`。
2. 仅改 `README.md` 测试基线相关行：把 `1525 passed / 7 skipped` 刷新为实测值（本轮下发参照 `1588 passed / 7 skipped`）、`747 passed` → 实测值（本轮下发参照 `750 passed`），并更新快照日期与复现命令口径（`PYTHONUTF8=1` + 全量 pytest / node --test）。行文保持既有「本行是带日期与命令的快照；投递前需重跑刷新」风格。
3. 若 `docs/STATUS.md`/`docs/EVIDENCE.md` 亦有同一基线快照数字（以 grep 实测为准），允许一并做最小数字同步；除此之外零改动。
4. PR 描述附：HEAD、`git status --short`、改前/改后行对比（可感效果）、验证命令输出摘要。

## Acceptance criteria

- AC1：README（及实测命中的其他文档）不再出现 `1525 passed` 与 `747 passed` 作为当前基线；新数字 `1588` / `750` 带日期与复现命令。
- AC2：数字必须以实现方本机实测为准，Verifier 亲自重跑同命令核对数值一致；实现方不得抄 B29 报告数字（模型/环境差异可能不同，如实记录实测值）。
- AC3：除基线数字/日期/命令行外零改动；不动叙述段、链接、结构、代码块。
- AC4：全量 `pytest`、`node --test`、`make_readme_figures.py --check`、`modgraph --check`、`git diff --check` 全过；CI 六阶段全绿。
- AC5：不关/不改任何 issue；不自行合并。

## Allowed paths

- `README.md`（仅基线快照行）
- `docs/STATUS.md`（仅基线快照行，如 grep 实测命中）
- `docs/EVIDENCE.md`（仅基线快照行，如 grep 实测命中）
- `plans/b30-a-baseline-truth.md`（契约入仓副本）

## Forbidden

- 不改代码/测试/flag/路由/ADR/CI/`.scratch/`/历史报告；不动 #159/#160/#161/#162/#196 或任何 issue。
- 不为凑数字改测试；数字以实测为准，不虚报。

## Verification commands（Verifier 亲自重跑）

```bash
git rev-parse HEAD; git status --short
git diff --name-only 69a863b..HEAD
grep -rn '1525 passed\|747 passed' README.md docs/STATUS.md docs/EVIDENCE.md || true   # 期望无命中
PYTHONUTF8=1 PYTHONPATH=src python -m pytest tests/ -q
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
python scripts/make_readme_figures.py --check
PYTHONPATH=src PYTHONIOENCODING=utf-8 python -m resualign.tools.modgraph --check
git diff --check 69a863b..HEAD
gh pr checks <PR号> -R shing26/ResuAlign-Lite   # 六阶段全终态 pass
```

- 人审四问 + owner 书面签收后协调方 REST merge commit 合并。

## 备注

若实测数字与 1588/750 不同（环境/依赖差异），如实记录实测值并写明命令与时间；不许倒推凑数。
