"""RA-GRAFT-1: seed an isolated temp instance, then screenshot every changed page."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "ra-graft-1-flow"))
import run_main_flow as flow  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

OUT = HERE
RESUME_AI = (
    "AI 应用开发版\n\n项目规则\n"
    "- 规则一：基于 FastAPI 搭建 RAG 检索服务，支持流式回答\n"
    "- 规则二：Agent 工具编排与评测集回归\n"
    "- 规则三：向量库召回率提升 30%\n"
    "- 规则四：这条超出最多 3 条规则的上限，不应显示\n"
)
RESUME_BACKEND = (
    "后端全栈版\n\n项目规则\n"
    "- 规则一：高并发订单服务，QPS 提升 2 倍\n"
    "- 规则二：Redis 缓存与会话治理\n"
)
RESUME_AGENT = (
    "Agent·RAG 版\n\n项目规则\n"
    "- 规则一：多工具 Agent 编排\n"
    "- 规则二：RAG 引用溯源与幻觉评测\n"
)


def seed(base: str, db_path: Path):
    resumes = {}
    for title, content in [
        ("AI 应用开发版", RESUME_AI),
        ("后端全栈版", RESUME_BACKEND),
        ("Agent·RAG 版", RESUME_AGENT),
    ]:
        row = flow.call(base, "POST", "/api/master-resumes", {"title": title, "content": content})
        resumes[title] = row
    resume_id = resumes["后端全栈版"]["resume_id"]

    # Main flow job: import JD -> align -> accept -> final draft -> record application
    session = flow.call(base, "POST", "/api/workbench/session/init", {
        "raw_jd": flow.JD_TEXT, "master_resume_id": resume_id, "granularity": "fine",
    })
    sid = session["session_id"]
    job = session.get("job") or {}
    job_id = job.get("job_id")
    if not job_id:
        st = flow.poll(lambda: (lambda s: s if (s.get("job") or {}).get("job_id") else None)(
            flow.call(base, "GET", f"/api/workbench/session/{sid}")), "job id", timeout=20)
        job_id = st["job"]["job_id"]
    flow.poll(lambda: (lambda j: j if (j.get("jd_profile") or {}).get("must_have_skills")
                       and not j.get("classification_pending") else None)(
        flow.call(base, "GET", f"/api/jobs/{job_id}")), "classification", timeout=45)
    flow.call(base, "POST", f"/api/jobs/{job_id}/workbench", {
        "master_resume_id": resume_id, "granularity": "fine", "run_eval": False,
    })
    aligned = flow.poll(lambda: (lambda j: j if j.get("alignment_status") in ("succeeded", "failed") else None)(
        flow.call(base, "GET", f"/api/jobs/{job_id}")), "alignment", timeout=90)
    if aligned.get("alignment_status") != "succeeded":
        raise RuntimeError(f"alignment failed: {aligned.get('alignment_error')}")
    diffs = aligned.get("diffs") or []
    accepted = flow.call(base, "POST", f"/api/jobs/{job_id}/workbench/accept", {
        "job_id": job_id, "accepted_indices": [0],
    })
    flow.call(base, "POST", f"/api/jobs/{job_id}/final-draft", {
        "draft": accepted["draft"], "accepted_diff_ids": [diffs[0]["diff_id"]],
    })
    today = dt.date.today().isoformat()
    flow.call(base, "POST", f"/api/jobs/{job_id}/application", {
        "channel": "官网", "applied_at": today, "notes": "RA-GRAFT-1 截图种子",
    })
    # Freeze an applied-draft snapshot in this temp demo DB via the normal
    # status-update path so the delivery-guard snapshot pill can be verified.
    flow.call(base, "PATCH", f"/api/jobs/{job_id}", {"status": "applied"})
    snaps = flow.call(base, "GET", f"/api/jobs/{job_id}/snapshots")
    print(f"SEEDED primary snapshots={len(snaps or [])}")

    extra = []
    def create(title, jd_text, company, location):
        return flow.call(base, "POST", "/api/jobs", {
            "title": title, "jd_text": jd_text, "company": company, "location": location,
        })

    j_draft = create(
        "数据平台工程师（久开待核实）",
        "招聘数据平台工程师，要求熟悉 Python、Airflow、ClickHouse 与数据治理。岗位编号 ra-graft-1-long-open。",
        "星河数据", "杭州",
    )
    j_interview = create(
        "高级后端工程师（面试中）",
        "招聘高级后端工程师，负责支付清结算系统，要求 Go/Python、MySQL、消息队列。岗位编号 ra-graft-1-interview。",
        "云杉支付", "上海",
    )
    j_offer = create(
        "平台架构师（已决定）",
        "招聘平台架构师，负责云原生平台与可观测性，要求 Kubernetes、Go、Service Mesh。岗位编号 ra-graft-1-offer。",
        "北辰云", "北京",
    )
    for row, status in [(j_interview, "interview"), (j_offer, "offer")]:
        flow.call(base, "PATCH", f"/api/jobs/{row['job_id']}", {"status": status})
    # Demo-only fixture: age the draft job past 30 days in this temp SQLite DB
    # so the long-open warning badge can be visually verified.
    old_ts = time.time() - 45 * 86400
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            "UPDATE library_jobs SET created_at=?, updated_at=? WHERE job_id=?",
            (old_ts, old_ts, j_draft["job_id"]),
        )
        con.commit()
    finally:
        con.close()
    # Demo-only screenshot fixture: seed one blocked (fabricated) diff on the
    # flow job so the zero-hallucination gate panel shows a real interception
    # row. Main-flow evidence was already produced before this fixture edit.
    blocked_demo = [{
        "diff_id": "demo-blocked-1",
        "original": "负责核心交易链路",
        "proposed": "主导日均十亿级交易链路并获年度最佳架构奖",
        "reason": "无来源新增：简历与 JD 均无此依据",
        "is_noop": False,
    }]
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            "UPDATE library_jobs SET invalid_diffs_json=? WHERE job_id=?",
            (json.dumps(blocked_demo, ensure_ascii=False), job_id),
        )
        con.commit()
    finally:
        con.close()
    extra.append(("draft-long-open", j_draft["job_id"]))
    extra.append(("interview", j_interview["job_id"]))
    extra.append(("offer", j_offer["job_id"]))
    print(f"SEEDED resumes={len(resumes)} primary_job={job_id} extra={extra}")
    return job_id, extra


def main():
    servers = flow.Servers()
    servers.start()
    base = servers.app_url
    shots = []
    errors = {"console": [], "page": []}
    try:
        job_id, extra = seed(base, servers.tmp_path / "jobs.db")
        # Clear the in-memory workbench session store while keeping the temp
        # SQLite DB (including the demo blocked-diff fixture) so the workspace
        # session hydrates from persisted job products.
        servers.restart_app()
        ws = flow.call(base, "GET", f"/api/workspace/session/{job_id}")
        print(f"WORKSPACE_SESSION invalid_diffs={len((ws.get('alignment') or {}).get('invalid_diffs') or [])} "
              f"diffs={len((ws.get('alignment') or {}).get('diffs') or [])}")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page = ctx.new_page()
            page.on("console", lambda m: errors["console"].append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda exc: errors["page"].append(str(exc)))

            def shot(name: str, full: bool = True):
                path = OUT / name
                page.screenshot(path=str(path), full_page=full)
                shots.append(path)
                print(f"SHOT {name} ({path.stat().st_size} bytes)")

            # 1. Dashboard
            page.goto(f"{base}/#/dashboard", wait_until="domcontentloaded")
            page.wait_for_selector("[data-graft-today-applied]", timeout=20000)
            page.wait_for_function(
                "() => (document.querySelector('[data-dashboard-funnel]')||{}).textContent?.includes('投递漏斗')",
                timeout=15000,
            )
            order = page.evaluate(
                """() => {
                  const f = document.querySelector('[data-dashboard-funnel]');
                  const k = document.querySelector('[data-dashboard-kpis]');
                  return !!(f && k && (f.compareDocumentPosition(k) & Node.DOCUMENT_POSITION_FOLLOWING));
                }"""
            )
            today_txt = page.locator("[data-graft-today-applied]").inner_text().replace("\n", " ")
            deemph = page.locator("[data-graft-skill-deemphasis]").evaluate(
                "el => ({cls: el.className, opacity: getComputedStyle(el).opacity})"
            )
            print(f"DASHBOARD funnel_above_kpi={order} today={today_txt!r} skill_deemph={deemph}")
            shot("01-dashboard.png")

            # 2. Workbench (alignment job)
            page.evaluate("location.hash = '#/workspace/%s'" % job_id)
            page.wait_for_selector("[data-surface-mode='optimizer']", timeout=25000)
            if page.locator("[data-wb-tab-v3='controls']").count() and not page.locator("[data-form='split-align']").first.is_visible():
                page.locator("[data-wb-tab-v3='controls']").first.click()
            toggle = page.locator("[data-wb-view-mode='diff']")
            if toggle.count() and not toggle.first.evaluate("el => el.classList.contains('active')"):
                toggle.first.click()
            page.wait_for_selector("[data-graft-coverage]", timeout=20000)
            page.wait_for_selector("[data-graft-blocked-gate]", timeout=20000)
            page.wait_for_selector("[data-graft-delivery-guard]", timeout=20000)
            page.wait_for_function(
                "() => (document.querySelector('[data-graft-delivery-guard]')||{}).textContent?.includes('1 份投递快照')",
                timeout=15000,
            )
            page.wait_for_timeout(800)
            wb = page.evaluate(
                """() => ({
                  coverage: document.querySelectorAll('[data-graft-coverage-item]').length,
                  coverage_text: (document.querySelector('[data-graft-coverage]')||{}).innerText?.slice(0,180),
                  blocked: document.querySelector('[data-graft-blocked-gate]')?.innerText?.slice(0,160),
                  guard: document.querySelector('[data-graft-delivery-guard]')?.innerText?.replace(/\\n+/g,' | ').slice(0,240),
                  diffs: document.querySelectorAll('[data-diff-list] .diff-card').length,
                })"""
            )
            print(f"WORKBENCH {wb}")
            shot("02-workbench.png")

            # 3. Jobs list + data menu
            page.evaluate("location.hash = '#/jobs'")
            page.wait_for_selector("[data-jh-shell]", timeout=20000)
            page.wait_for_selector("[data-jh-list] .jh-job", timeout=20000)
            page.locator("[data-jobs-data-menu] summary").click()
            page.wait_for_selector("[data-jobs-data-menu][open]", timeout=10000)
            menu_txt = page.locator("[data-jobs-data-menu]").inner_text().replace("\n", " | ")
            long_open = page.locator("[data-graft-long-open]").count()
            print(f"JOBS_LIST menu={menu_txt!r} long_open_badges={long_open}")
            shot("03-jobs-list.png")

            # 4. Jobs track (four columns + quick cards)
            page.locator("[data-graft-track-toggle]").click()
            page.wait_for_selector("[data-graft-track] .graft-quick-card", timeout=15000)
            page.wait_for_timeout(500)
            cols = page.evaluate(
                """() => Object.fromEntries([...document.querySelectorAll('[data-graft-track-column]')].map(
                  c => [c.dataset.graftTrackColumn, {
                    count: c.querySelectorAll('.graft-quick-card').length,
                    head: (c.querySelector('h3')||{}).textContent,
                    title: (c.querySelector('.graft-quick-card strong')||{}).textContent,
                    longOpen: c.querySelectorAll('[data-graft-long-open]').length,
                  }]))"""
            )
            print(f"JOBS_TRACK {cols}")
            shot("04-jobs-track.png")

            # 5. Quick card modal
            page.locator("[data-graft-quick-open]").first.click()
            page.wait_for_selector(".modal-backdrop", timeout=10000)
            page.wait_for_function(
                "() => (document.querySelector('.modal-backdrop')||{}).textContent?.includes('快捷卡片')",
                timeout=10000,
            )
            page.wait_for_selector(".modal-backdrop [data-graft-delivery-guard]", timeout=10000)
            shot("05-jobs-quick-modal.png", full=False)
            page.keyboard.press("Escape")
            page.wait_for_timeout(300)

            # 6. Resume center version library
            page.evaluate("location.hash = '#/resume/list'")
            page.wait_for_selector("[data-graft-version-library]", timeout=20000)
            page.wait_for_selector("[data-graft-version-library] [data-graft-version]", timeout=10000)
            lib = page.evaluate(
                """() => ({
                  cards: document.querySelectorAll('[data-graft-version]').length,
                  names: [...document.querySelectorAll('[data-graft-version] strong')].map(e => e.textContent),
                  rules: [...document.querySelectorAll('[data-graft-version]')].map(c => c.querySelectorAll('li').length),
                  skeletons: document.querySelectorAll('[data-graft-version].is-skeleton').length,
                })"""
            )
            print(f"RESUME_LIBRARY {lib}")
            shot("06-resume-center.png")

            # 7. Settings simple + expert
            page.evaluate("try { localStorage.setItem('resualign.settingsMode', 'simple'); } catch(e) {}")
            page.evaluate("location.hash = '#/settings'")
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector("[data-graft-balance]", timeout=20000)
            page.wait_for_selector("[data-graft-auth-card]", timeout=20000)
            page.wait_for_selector("[data-graft-settings-guardrail]", timeout=20000)
            page.wait_for_selector("[data-settings-mode-switch]", timeout=10000)
            simple_txt = page.locator("[data-graft-balance]").inner_text().replace("\n", " | ")
            print(f"SETTINGS_SIMPLE balance={simple_txt!r} "
                  f"mode={page.locator('[data-settings-mode-switch] .is-active').inner_text()!r}")
            shot("07-settings-simple.png")
            page.locator(".settings-view").evaluate("el => el.scrollTo(0, el.scrollHeight)")
            page.wait_for_timeout(500)
            shot("07b-settings-simple-lower.png")

            page.locator('[data-action="settings-mode-expert"]').click()
            page.wait_for_selector("[data-local-ingest-panel]", timeout=15000)
            page.wait_for_selector("[data-automation-panel]", timeout=15000)
            page.wait_for_selector("[data-graft-settings-guardrail]", timeout=15000)
            page.wait_for_timeout(600)
            page.locator(".settings-view").evaluate("el => el.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            expert_txt = page.locator(".settings-view").inner_text()
            print("SETTINGS_EXPERT checks=" + str({
                "simple_expert_switch": page.locator("[data-settings-mode-switch]").count() > 0,
                "automation": "自动化规则" in expert_txt,
                "ingest_token": "本地摄入 Token" in expert_txt,
                "balance": "余额分型" in expert_txt,
                "auth401": "401 状态卡" in expert_txt,
                "backup": "整库备份" in expert_txt,
            }))
            shot("08-settings-expert.png")
            page.locator(".settings-view").evaluate("el => el.scrollTo(0, el.scrollHeight)")
            page.wait_for_timeout(500)
            shot("08b-settings-expert-lower.png")

            ctx.close()
            browser.close()
    finally:
        servers.stop()

    severe = [e for e in errors["console"] if "favicon" not in e.lower() and "failed to load" not in e.lower()]
    print(f"CONSOLE_ERRORS={len(severe)} PAGE_ERRORS={len(errors['page'])}")
    for err in errors["page"] + severe:
        print(f"ERROR: {err}")
    print("SHOTS " + " ".join(p.name for p in shots))
    if errors["page"] or severe:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
