# 契约 — ResuAlign 职位库深链筛选粘住（P1，冻结 v1.0）

## 基线
仓库 shing26/ResuAlign-Lite，base main `c9e3d570957daa2d69fb765315ca6b593b98a5d9`（2026-12-06）。

审计事实：
- `src/resualign/static/app/main.js:306-312`：hash 的 status 写进全局 `state.filters`；`:298-325` `applyJobsQuery` 只覆盖 URL 中出现的键，**不清空缺席键**。
- `src/resualign/static/app/job-hall.js:2017-2046`：搜索/筛选 change 只 `paintResults()`，不发请求；`:2086-2093` 首次加载才带查询串。
- `:1810-1835` `resetFilters()` 只 `renderShell()`（`:651-656` 只重画），不 fetch；`writeJobsHash`（`:1528-1538`）只写 job/view/advance，不写 status。
- 入口：`dashboard-view.js:161-170` 四个 KPI 深链。

## Allowed paths
- `src/resualign/static/app/main.js`
- `src/resualign/static/app/job-hall.js`
- `src/resualign/static/app/dashboard-view.js`（仅当深链参数需要修正）
- `tests/frontend/**` 下新增/扩展测试文件
- `plans/design-b3-ra-filter.md`（契约原样 + 实施记录）

## Acceptance criteria
- **AC1 深链不残留**：每次从 URL 应用查询时，`filters` 必须等于 URL 中出现的键（缺席键清空），不得继承上一轮全局状态；从 `#/jobs?status=applied` 改成无筛选 URL 后列表按全库拉取。
- **AC2 改筛选即重拉**：状态下拉/搜索/其它筛选变化都重新请求服务端（带当前完整筛选），不是只在旧子集里重画；重置筛选清空条件并重新拉取全库。
- **AC3 防并发**：快速连续改筛选时，旧请求结果不得覆盖新请求（in-flight 序号/AbortController 任选）；最终列表与 URL 一致。
- **AC4 测试**：`tests/frontend` 下行为级测试（happy-dom + stub fetch）：深链 status=applied 后点重置 → 发一次不带 status 的请求；把 status 改为 interview → 发带新值的请求；旧实现必须红（只重画不请求或保留旧键）。
- **AC5 门禁全绿**：
  ```
  npm install --prefix tests/frontend --no-audit --no-fund
  node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
  node tests/frontend/imports-check.mjs
  for f in src/resualign/static/app/*.js; do node --input-type=module --check < "$f"; done
  ```
- **AC6 范围**：不改后端/接口；不改既有断言；diff 只允许上述文件。

## Forbidden
- 改后端路由/服务；用前端重画冒充重新拉取；新增依赖；合并、关闭 PR。

---

# 实施记录

## 分支与基线
- 独立 worktree：`D:\orca\workspaces\ResuAlign-Lite\b3-ra-filter`
- 分支：`shing26/b3-ra-filter`，起点 = `c9e3d570957daa2d69fb765315ca6b593b98a5d9`
- 实施前 `git status --short` 为空。

## 改动文件（全部在 Allowed paths 内）
1. `src/resualign/static/app/main.js`
   - `handleRoute.applyJobsQuery` 改为**先整份重置** `state.filters`（与
     `events.js` 的默认值一致）再按 URL 覆盖出现的键；URL 缺席的
     status/search/job_function/seniority/city/audience/sort/advance 一律回到
     默认值。这修掉「深链 applied → 无筛选 URL 仍 applied」的粘住来源。
   - `sort` 白名单补 `salary_desc` / `deadline_asc`，使职位页写回 URL 的
     5 种排序都能被深链/刷新还原。
   - `goto-skill` 兜底由「写 state.filters 再 navigate」改为直接
     `window.location.hash = "#/jobs?search=..."`：筛选只认 URL 后，state
     写入会在路由应用查询时被重置，必须进 hash。
2. `src/resualign/static/app/job-hall.js`
   - 新增 `serverQuerySignature(advance)`：服务端可理解的筛选/排序/advance
     的稳定签名；`hall.jobsQuery` 记录首屏请求的签名，`hall.laneQuery`
     记录服务端结果集的签名。客户端独有筛选（audience/salary/match/saved/
     recent）故意不进签名——它们只在已正确的服务端超集上收窄。
   - `loadLane` 泛化为 `applyFilterQuery({force})`：
     - 签名等于首屏签名 → 直接复用 `hall.jobs`（不重复请求）；
     - 签名等于已加载结果 → 重画；
     - 否则发起 `GET /api/jobs?view=summary&limit=500&sort=…&search=…&
       job_function=…&seniority=…&status=…&advance=…`，结果写 `laneJobs`；
     - 不带任何服务端筛选的请求同时就是全库页，顺手替换 `hall.jobs`，
       指标/筛选项列表随之回到全库口径；
     - `laneToken` 单调递增，过期响应直接丢弃（AC3）。
   - 重置筛选：清空 hall/state filters、取消搜索 debounce、写干净的 hash，
     然后 `renderShell()` 之后 `applyFilterQuery({force:true})` 强制重拉全库
     （AC2；即使内存里已有同签名结果）。
   - 搜索输入：立即本地收窄 + 250ms debounce 后发服务端请求（AC2），
     避免逐键请求但保证最终以服务端结果为准。
   - 状态/职能/职级/城市/薪资/匹配分下拉、排序、audience 切换都走
     `applyFilterQuery`；`writeJobsHash` 现在把 status/search/job_function/
     seniority/city/audience/sort 一并写回 URL，选中岗位或切视图不再丢
     status（AC1/AC3）。
   - 删除只写不读的 `hall.laneKey`；`SERVER_SORTS` 提前到模块顶部复用。
3. `tests/frontend/dom/jobs-filter-refetch.test.mjs`（新增，未改任何既有断言）
   - 5 个行为级用例：深链 applied 只拉子集；点「清除」发一次不带 status 的
     请求并恢复全库；状态下拉改 interview 发带新值的请求；搜索词进请求；
     慢的 applied 响应不能覆盖后来的 interview 结果（token 防并发）。

## 旧实现红证据（base `c9e3d57`，实施前原样运行）
命令：
```
node --test tests/frontend/dom/jobs-filter-refetch.test.mjs
```
结果：`pass 1 / fail 4`（新增测试文件，源码仍是 base）：
```
✖ clearing the filter refetches the whole library without status
  Error: waitFor timeout: reset issues a request without status
✖ changing the status select refetches with the new status
  Error: waitFor timeout: status change reaches the server
✖ typing in the search box refetches with the keyword
  Error: waitFor timeout: search reaches the server
✖ a slow older request cannot overwrite a newer filter result
  Error: waitFor timeout: library restored
```
第 1 个用例（深链只拉 applied 子集）在旧实现即通过，说明失败点正是
「改筛选不请求 / 重置不重拉」，不是夹具问题。
复现方式：`git checkout c9e3d57 -- src/resualign/static/app/main.js
src/resualign/static/app/job-hall.js` 后跑上述命令，再 `git checkout HEAD --`
恢复。

## 门禁原始输出（实施后，工作区 = 提交前状态）
```
$ npm install --prefix tests/frontend --no-audit --no-fund
（exit 0）
$ node --test tests/frontend/*.test.mjs tests/frontend/dom/*.test.mjs tests/extension/*.test.mjs
ℹ tests 704
ℹ pass 704
ℹ fail 0
ℹ cancelled 0
ℹ skipped 0
ℹ todo 0
$ node tests/frontend/imports-check.mjs
import graph OK
$ for f in src/resualign/static/app/*.js; do node --input-type=module --check < "$f"; done
（0 个失败）
```
新增文件单独运行：`tests 5 / pass 5 / fail 0`。

## 范围自查
- 未改后端路由/服务/接口契约；未新增依赖。
- 未改既有测试断言；只新增 `tests/frontend/dom/jobs-filter-refetch.test.mjs`。
- `dashboard-view.js` 未改：四个 KPI 深链（`#/jobs?status=…`）本身正确，
  问题在接收端，已由 applyJobsQuery + 服务端重拉修复。
