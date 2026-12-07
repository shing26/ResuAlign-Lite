# #224 — revive 到「已投递」后对齐投递事实源

- 仓库：shing26/ResuAlign-Lite
- base：`main` = `e58541974ba0ff358e3036c4881563060c3f4b3e`（#223 merge）
- 分支：`fix/224-revive-rejected-fact-source`
- 上游：issue #224、PR #223 独立验证报告 §3 第 4 项 / §7 第 1 条

## 问题

B6-RA 把 `rejected` 定为终态后，`PATCH /api/jobs/{id}`（`revive=true`，
目标 `applied`）能把岗位从「拒信」带回「已投递」，但
`upsert_job_application` 的 applied 刷新分支不重写已有 application 的
`status`，事实源仍停在 `rejected`。随后漏斗
`PATCH /api/jobs/{id}/application` 改 interview/offer 会命中 #223 的终态
guard 返回 422，用户只能绕行走岗位 PATCH。

## 实现（最小）

`job_library/__init__.py::upsert_job_application` 的 existing 分支：
当已有 application 的 canonical 状态为 `rejected`，且岗位当前 canonical
状态已是 `applied`/`interview`/`offer`（只可能由显式 revive 产生）时，
把 application 的 `status` 对齐到岗位当前状态。`outcome_at` 保持原值，
不重写历史；岗位的 `rejected_at` 仍按 revive 语义保留。

不改 schema、不新增迁移、不改历史数据；`withdrawn` 行为不动。

## Allowed paths

- `src/resualign/job_library/__init__.py`
- `tests/api/test_job_applications_api.py`
- `plans/224-revive-rejected-fact-source.md`

需要其它文件时停止并回报，不得自行扩围。

## Acceptance criteria

1. 已投递 → PATCH application `rejected`（岗位「拒信」）→
   `PATCH /api/jobs/{id}` `{"status":"applied","revive":true}` 后：
   job canonical `applied`，application canonical `applied`。
2. 紧接着漏斗 `PATCH /api/jobs/{id}/application` `interview`（再 `offer`）
   返回 200，application 与 job 同步推进。
3. #223 的直接退出 guard 不变：application 仍为 rejected 时，PATCH
   applied/interview/offer/withdrawn 仍 422。
4. 未投递岗位不得因 revive 凭空创建 application；`withdrawn` 的既有行为
   与 base 一致。
5. 回归测试覆盖 AC1/AC2；既有失败路径断言不删除、不弱化。
6. 行为级红：只回退本次对齐实现（保留测试）时，新测试必须因
   application 仍为 `rejected` 而失败；恢复后全绿。
7. 门禁见下，覆盖率 ≥85%。

## Verification commands

```
python -m pytest tests/ -q
npm install --prefix tests/frontend --no-audit --no-fund
node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
node tests/frontend/imports-check.mjs
python -m pytest tests/ -q --cov=resualign --cov-fail-under=85
python -m ruff check src/ tests/ benchmarks/ run.py
```

## 证据

- 行为级红（只回退 `upsert_job_application` 的对齐块，保留测试）：
  `test_revive_rejected_job_to_applied_aligns_application` →
  `AssertionError: assert 'rejected' == 'applied'`（1 failed）。
- 恢复后 `tests/api/test_job_applications_api.py` → **18 passed**。

## Forbidden

- 放宽 #223 的 rejected 终态 guard；把「拒信」重新映射回 withdrawn。
- 迁移/批量改写历史数据；新增数据库字段或迁移。
- 删除/弱化既有断言、跳过测试、关闭 lint/typecheck、伪造通过。
- 顺手修改 withdrawn 语义或无关模块。
