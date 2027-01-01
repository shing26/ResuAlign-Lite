"""E2E: RA-GENERIC-1 empty state, import assignment and custom directions."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import pytest
from helpers import assert_clean_page, capture_errors, expect

pytestmark = pytest.mark.e2e

SYNTHETIC_RESUME = (
    "# Summary\n"
    "Synthetic Candidate\n\n"
    "## Projects\n\n"
    "### QA Platform\n"
    "- Built automated test pipelines and quality gates\n"
    "- Wrote Python checks for synthetic fixtures\n\n"
    "## Skills\n"
    "Python, Playwright\n"
)

RAG_RESUME = (
    "# Summary\n"
    "Synthetic Candidate\n\n"
    "## Projects\n\n"
    "### Retrieval Assistant\n"
    "- Built RAG retrieval pipelines for synthetic documents\n"
    "- Coordinated Agent tools for synthetic workflows\n\n"
    "## Skills\n"
    "Python, RAG\n"
)


def _request(
    base_url: str,
    method: str,
    path: str,
    payload: dict | None = None,
    token: str = "",
) -> tuple[int, dict | None]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        base_url + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, json.loads(raw) if raw else None


def _wait_modal_closed(page) -> None:
    page.wait_for_function(
        "() => !document.querySelector('.modal-backdrop')", timeout=15000
    )


def _fresh_token(base_url: str) -> str:
    tag = str(time.time_ns())
    email = f"ra-generic-{tag}@example.com"
    password = f"E2E-synthetic-{tag}!aA1"
    signup_status, _ = _request(
        base_url,
        "POST",
        "/api/auth/signup",
        {"email": email, "password": password},
    )
    expect(signup_status in (201, 409), f"signup failed: {signup_status}")
    login_status, login_body = _request(
        base_url,
        "POST",
        "/api/auth/login",
        {"email": email, "password": password},
    )
    expect(login_status == 200 and login_body is not None, "login failed")
    return login_body["token"]


def test_empty_import_confirmation_and_custom_direction_screenshots(
    browser, base_url, artifacts_dir
):
    tag = str(time.time_ns())
    email = f"ra-generic-{tag}@example.com"
    password = f"E2E-synthetic-{tag}!aA1"
    signup_status, _ = _request(
        base_url,
        "POST",
        "/api/auth/signup",
        {"email": email, "password": password},
    )
    expect(signup_status in (201, 409), f"signup failed: {signup_status}")
    login_status, login_body = _request(
        base_url,
        "POST",
        "/api/auth/login",
        {"email": email, "password": password},
    )
    expect(login_status == 200 and login_body is not None, "login failed")
    token = login_body["token"]

    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    errors = capture_errors(page)
    page.add_init_script(
        "try { localStorage.setItem('resualign_token', "
        f"{json.dumps(token)}); }} catch (error) {{}}"
    )
    try:
        page.goto(f"{base_url}/#/resume/list", wait_until="domcontentloaded")
        page.wait_for_selector("[data-resume-library]", timeout=15000)
        expect(
            page.locator("[data-resume-library-empty]").count() == 1,
            "fresh tenant should see the empty direction area",
        )
        expect(
            page.locator("[data-resume-ats-panel]").count() == 0,
            "ATS card must stay hidden without a resume",
        )
        expect(
            page.locator("[data-resume-extension-panel]").count() == 0,
            "extension card must stay hidden without a resume",
        )
        expect(
            page.locator("[data-resume-userscript-panel]").count() == 0,
            "userscript card must stay hidden without a resume",
        )
        page.screenshot(
            path=str(artifacts_dir / "ra-generic-empty-1280x800.png")
        )

        # One-click preset creates the four template directions from the catalog.
        page.locator(
            '[data-action="resume-library-templates"]'
        ).first.click()
        page.wait_for_selector(".modal-backdrop", timeout=10000)
        expect(
            page.locator(
                "[data-resume-template-grid] .graft-version-card"
            ).count()
            == 4,
            "one-click preset should show the four template cards",
        )
        page.locator(
            '[data-action="resume-library-templates-apply"]'
        ).click()
        _wait_modal_closed(page)
        page.wait_for_function(
            """() => document.querySelectorAll('[data-resume-direction]').length === 4""",
            timeout=15000,
        )

        _request(
            base_url,
            "POST",
            "/api/resume-directions",
            {"name": "测试开发", "description": "自动化测试与质量保障"},
            token,
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("[data-resume-library]", timeout=15000)
        page.set_input_files(
            "#resume-upload-input",
            {
                "name": "synthetic-resume.txt",
                "mimeType": "text/plain",
                "buffer": SYNTHETIC_RESUME.encode("utf-8"),
            },
        )
        page.wait_for_selector(
            '[data-form="resume-import-assign"]', timeout=15000
        )
        expect(
            page.locator("[data-import-match-reason]").count() >= 1,
            "preselection must show its matching reason",
        )
        expect(
            page.locator("[data-import-direction]:checked").count() >= 1,
            "matching direction should be preselected",
        )
        direction_status, direction_body = _request(
            base_url, "GET", "/api/resume-directions", token=token
        )
        expect(
            direction_status == 200 and direction_body is not None,
            "directions should load",
        )
        by_name = {
            item["name"]: item["direction_id"]
            for item in direction_body["directions"]
        }
        qa_id = by_name["测试开发"]
        ai_id = by_name["AI 应用开发版"]
        java_id = by_name["Java 版"]
        checked_ids = page.evaluate(
            """() => Array.from(
                document.querySelectorAll('[data-import-direction]:checked')
            ).map((el) => el.value)"""
        )
        expect(
            qa_id in checked_ids,
            "QA direction should be preselected for the QA resume",
        )
        expect(
            ai_id not in checked_ids,
            "AI direction should not be preselected for the QA resume",
        )
        # The user can change every preselected choice and multi-select.
        page.evaluate(
            """(ids) => {
                document.querySelectorAll('[data-import-direction]').forEach(
                    (el) => { el.checked = ids.includes(el.value); }
                );
            }""",
            [ai_id, java_id],
        )
        page.screenshot(
            path=str(
                artifacts_dir / "ra-generic-import-assignment-1280x800.png"
            )
        )
        page.locator(
            '[data-form="resume-import-assign"] button[type="submit"]'
        ).click()
        _wait_modal_closed(page)
        page.wait_for_selector("[data-resume-variant]", timeout=15000)
        variant_status, variant_body = _request(
            base_url, "GET", "/api/resume-variants", token=token
        )
        expect(
            variant_status == 200 and variant_body is not None,
            "variants should load",
        )
        assigned = {
            item["direction_id"] for item in variant_body["variants"]
        }
        expect(
            assigned == {ai_id, java_id},
            f"user-modified multi-select should persist, got {assigned}",
        )

        page.locator(
            '[data-action="resume-library-direction-create"]'
        ).first.click()
        page.wait_for_selector(
            '[data-form="resume-library-direction"]', timeout=10000
        )
        page.fill(
            '[data-form="resume-library-direction"] input[name="name"]',
            "数据产品经理版",
        )
        page.fill(
            '[data-form="resume-library-direction"] textarea[name="description"]',
            "面向数据产品与增长分析岗位",
        )
        page.click(
            '[data-form="resume-library-direction"] button[type="submit"]'
        )
        _wait_modal_closed(page)
        page.wait_for_function(
            """() => [...document.querySelectorAll('[data-resume-direction]')]
                .some((card) => card.textContent.includes('数据产品经理版'))""",
            timeout=10000,
        )
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(
            path=str(
                artifacts_dir
                / "ra-generic-custom-direction-1280x800.png"
            )
        )
        assert_clean_page(errors, "RA-GENERIC-1 flow")
    finally:
        context.close()


def test_rag_preselection_reason_and_override(browser, base_url):
    token = _fresh_token(base_url)
    rag_status, rag = _request(
        base_url,
        "POST",
        "/api/resume-directions",
        {"name": "Agent·RAG 版", "description": "面向检索增强与智能体岗位"},
        token,
    )
    java_status, java = _request(
        base_url,
        "POST",
        "/api/resume-directions",
        {"name": "Java 版", "description": "面向 Java 服务端岗位"},
        token,
    )
    expect(
        rag_status == 201 and java_status == 201,
        "directions should be created",
    )
    rag_id = rag["direction_id"]
    java_id = java["direction_id"]

    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    errors = capture_errors(page)
    page.add_init_script(
        "try { localStorage.setItem('resualign_token', "
        f"{json.dumps(token)}); }} catch (error) {{}}"
    )
    try:
        page.goto(f"{base_url}/#/resume/list", wait_until="domcontentloaded")
        page.wait_for_selector("[data-resume-library]", timeout=15000)
        page.set_input_files(
            "#resume-upload-input",
            {
                "name": "synthetic-rag-resume.txt",
                "mimeType": "text/plain",
                "buffer": RAG_RESUME.encode("utf-8"),
            },
        )
        page.wait_for_selector(
            '[data-form="resume-import-assign"]', timeout=15000
        )
        reasons = page.locator("[data-import-match-reason]")
        expect(
            reasons.count() >= 1
            and "RAG" in reasons.first.inner_text(),
            "RAG fixture should show its matching reason",
        )
        expect(
            page.locator(
                f'[data-import-direction][value="{rag_id}"]'
            ).is_checked(),
            "RAG direction should be preselected",
        )
        page.uncheck(f'[data-import-direction][value="{rag_id}"]')
        page.check(f'[data-import-direction][value="{java_id}"]')
        page.locator(
            '[data-form="resume-import-assign"] button[type="submit"]'
        ).click()
        _wait_modal_closed(page)
        page.wait_for_selector("[data-resume-variant]", timeout=15000)
        status, body = _request(
            base_url, "GET", "/api/resume-variants", token=token
        )
        expect(status == 200 and body is not None, "variants should load")
        assigned = {item["direction_id"] for item in body["variants"]}
        expect(
            assigned == {java_id},
            f"override should persist only the user choice, got {assigned}",
        )
        assert_clean_page(errors, "RA-GENERIC-1 RAG preselection")
    finally:
        context.close()


def test_skip_import_unclassified_consistent_across_list_detail_api(
    browser, base_url
):
    token = _fresh_token(base_url)
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    page = context.new_page()
    errors = capture_errors(page)
    page.add_init_script(
        "try { localStorage.setItem('resualign_token', "
        f"{json.dumps(token)}); }} catch (error) {{}}"
    )
    try:
        page.goto(f"{base_url}/#/resume/list", wait_until="domcontentloaded")
        page.wait_for_selector("[data-resume-library]", timeout=15000)
        page.set_input_files(
            "#resume-upload-input",
            {
                "name": "synthetic-skip-resume.txt",
                "mimeType": "text/plain",
                "buffer": SYNTHETIC_RESUME.encode("utf-8"),
            },
        )
        page.wait_for_selector(
            '[data-form="resume-import-assign"]', timeout=15000
        )
        page.locator('[data-action="resume-import-skip"]').click()
        _wait_modal_closed(page)
        page.wait_for_selector(
            "[data-resume-card] [data-resume-unclassified]", timeout=15000
        )
        expect(
            "未分类"
            in page.locator(
                "[data-resume-card] [data-resume-unclassified]"
            ).first.inner_text(),
            "list card should show the unclassified badge after skip",
        )
        list_status, listed = _request(
            base_url, "GET", "/api/master-resumes", token=token
        )
        expect(
            list_status == 200 and listed is not None and len(listed) == 1,
            "skipped import should create one canonical resume",
        )
        expect(
            listed[0]["unclassified"] is True,
            "list API should mark the skipped resume unclassified",
        )
        resume_id = listed[0]["resume_id"]
        detail_status, detail = _request(
            base_url,
            "GET",
            f"/api/master-resumes/{resume_id}",
            token=token,
        )
        expect(
            detail_status == 200 and detail is not None,
            "detail API should load the skipped resume",
        )
        expect(
            detail["unclassified"] is True,
            "detail API should mark the skipped resume unclassified",
        )
        page.locator(
            "[data-resume-card] [data-action='open-resume-archive']"
        ).first.click()
        page.wait_for_selector(
            "h2 [data-resume-unclassified]", timeout=15000
        )
        expect(
            page.locator(
                "h2 [data-resume-unclassified]"
            ).inner_text().strip()
            == "未分类",
            "detail view should show the same unclassified badge",
        )
        assert_clean_page(errors, "RA-GENERIC-1 skip unclassified")
    finally:
        context.close()
