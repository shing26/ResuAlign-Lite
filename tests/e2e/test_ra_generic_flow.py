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

        _request(
            base_url,
            "POST",
            "/api/resume-directions",
            {"name": "测试开发", "description": "自动化测试与质量保障"},
            token,
        )
        _request(
            base_url,
            "POST",
            "/api/resume-directions",
            {"name": "AI 应用开发版", "description": "AI 应用与 Agent"},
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
