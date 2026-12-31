"""E2E: resume library custom directions, deterministic sync and pinned runs.

Journey 1 drives the resume library through the real UI: optional templates,
custom directions, explicit source selection, project/rule configuration,
auto sync after a source save, read-only variant detail, manual stale sync,
explicit rebind (mismatch -> needs_review -> fix selection), source-delete 409
and detach. It also captures 1280x800 and 390x844 screenshots and asserts no
horizontal overflow.

Journey 2 verifies the workbench selector groups canonical resumes and
variants, records the pinned version on the job, and keeps an in-flight run
pinned while the source syncs the variant to a newer version.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

import pytest
from helpers import (
    assert_clean_page,
    capture_errors,
    expect,
    poll_until,
    wait_for_function,
)

pytestmark = pytest.mark.e2e

CONTENT_A = (
    "# Summary\n"
    "E2E 版本库 Alice\n\n"
    "## Projects\n\n"
    "### Alpha\n"
    "- Alpha fact\n\n"
    "### Beta\n"
    "- Beta fact\n\n"
    "## Skills\n"
    "Python\n"
)

CONTENT_B = (
    "# Summary\n"
    "E2E 版本库 Bob\n\n"
    "## Projects\n\n"
    "### Gamma\n"
    "- Gamma fact\n\n"
    "## Skills\n"
    "Go\n"
)

WORKBENCH_CONTENT = (
    "E2E 版本库工作台主简历\n\n"
    "工作经历\n"
    "- 使用 Python 开发后端服务\n"
    "- 使用 Redis 做缓存与会话管理\n"
)

LIBRARY = "[data-resume-library]"
VARIANT_FORM = '[data-form="resume-library-variant"]'
DIRECTION_FORM = '[data-form="resume-library-direction"]'


def _raw_request(
    base_url: str, method: str, path: str, payload: dict | None = None
) -> tuple[int, dict | None]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data else {}
    request = urllib.request.Request(
        base_url + path, data=data, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, json.loads(raw) if raw else None


def _assert_no_overflow(page, label: str) -> None:
    overflow = page.evaluate(
        """() => ({
            scroll: document.documentElement.scrollWidth,
            client: document.documentElement.clientWidth,
        })"""
    )
    expect(
        overflow["scroll"] <= overflow["client"] + 1,
        f"{label} overflows horizontally: {overflow}",
    )


def _wait_modal_closed(page) -> None:
    page.wait_for_function(
        "() => !document.querySelector('.modal-backdrop')", timeout=10000
    )


def _direction_by_name(api_call, name: str) -> dict:
    directions = api_call("GET", "/api/resume-directions")["directions"]
    found = next((item for item in directions if item["name"] == name), None)
    expect(found is not None, f"direction {name!r} should exist")
    return found


def _variant_for(api_call, variant_id: str) -> dict:
    return api_call("GET", f"/api/resume-variants/{variant_id}")


def test_resume_library_ui_custom_direction_variant_sync_and_rebind(
    page, base_url, api_call, artifacts_dir, browser
):
    errors = capture_errors(page)
    tag = f"resume-lib-{time.time_ns()}"
    source_a = api_call(
        "POST",
        "/api/master-resumes",
        {"title": f"E2E 版本库源 A {tag}", "content": CONTENT_A},
    )
    source_b = api_call(
        "POST",
        "/api/master-resumes",
        {"title": f"E2E 版本库源 B {tag}", "content": CONTENT_B},
    )
    source_a_id = source_a["resume_id"]
    source_b_id = source_b["resume_id"]
    variant_id = None
    existing_variant_id = None
    direction_ids: list[str] = []
    try:
        page.goto(f"{base_url}/#/resume/list", wait_until="domcontentloaded")
        page.wait_for_selector(LIBRARY, timeout=15000)
        expect(
            page.locator("[data-resume-library-empty]").count() == 1,
            "fresh tenant should see the empty version library",
        )
        expect(
            "AI 应用开发版" not in page.locator(LIBRARY).inner_text(),
            "templates must not be auto-seeded into the library",
        )

        # --- 1. Optional recommendation templates -----------------------
        page.locator(
            f'{LIBRARY} [data-action="resume-library-templates"]'
        ).first.click()
        modal = page.locator(".modal-backdrop")
        modal.wait_for(timeout=10000)
        expect(
            modal.locator(
                "[data-resume-template-grid] .graft-version-card"
            ).count()
            == 4,
            "template picker should expose the four optional seeds from the catalog",
        )
        expect(
            modal.locator('[data-action="resume-library-template-use"]').count()
            == 0,
            "templates must not be created one by one",
        )
        modal.locator('[data-action="close-modal"]').click()
        _wait_modal_closed(page)
        expect(
            api_call("GET", "/api/resume-directions")["directions"] == [],
            "closing the template picker must not leave four cards",
        )
        expect(
            page.locator("[data-resume-direction]").count() == 0,
            "closing the template picker must not render four cards",
        )

        existing_direction = api_call(
            "POST",
            "/api/resume-directions",
            {"name": "AI 应用开发版", "description": "既有方向"},
        )
        direction_ids.append(existing_direction["direction_id"])
        existing_variant = api_call(
            "POST",
            "/api/resume-variants",
            {
                "direction_id": existing_direction["direction_id"],
                "source_resume_id": source_a_id,
                "name": "既有归属版本",
                "selected_projects": [],
                "project_rules": [],
                "sync_mode": "manual",
            },
        )
        existing_variant_id = existing_variant["resume_id"]
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(LIBRARY, timeout=15000)

        page.locator(
            f'{LIBRARY} [data-action="resume-library-templates"]'
        ).first.click()
        modal = page.locator(".modal-backdrop")
        modal.wait_for(timeout=10000)
        modal.locator('[data-action="resume-library-templates-apply"]').click()
        _wait_modal_closed(page)
        wait_for_function(
            page,
            """() => document.querySelectorAll("[data-resume-direction]").length === 4""",
            timeout=15000,
        )
        directions = api_call("GET", "/api/resume-directions")["directions"]
        expected_names = sorted(
            ["AI 应用开发版", "后端全栈版", "Agent·RAG 版", "Java 版"]
        )
        expect(
            sorted(item["name"] for item in directions) == expected_names,
            f"one-click should create the four template directions, got "
            f"{[item['name'] for item in directions]}",
        )
        preserved = _direction_by_name(api_call, "AI 应用开发版")
        expect(
            preserved["direction_id"] == existing_direction["direction_id"],
            "existing direction must be preserved, not replaced",
        )
        for item in directions:
            if item["direction_id"] != existing_direction["direction_id"]:
                direction_ids.append(item["direction_id"])
        preserved_variant = _variant_for(api_call, existing_variant_id)
        expect(
            preserved_variant["direction_id"]
            == existing_direction["direction_id"]
            and preserved_variant["resume_id"] == existing_variant_id,
            "existing variant ownership must be retained",
        )
        # Archive the seeded ownership so later source-delete checks stay clean.
        _raw_request(
            base_url,
            "DELETE",
            f"/api/resume-variants/{existing_variant_id}",
        )

        # --- 2. Custom direction create + keyboard-accessible reorder ---
        page.locator(
            f'{LIBRARY} [data-action="resume-library-direction-create"]'
        ).first.click()
        page.wait_for_selector(DIRECTION_FORM, timeout=10000)
        page.fill(f'{DIRECTION_FORM} input[name="name"]', "数据产品经理版")
        page.fill(
            f'{DIRECTION_FORM} textarea[name="description"]',
            "面向数据产品与增长分析岗位",
        )
        page.click(f'{DIRECTION_FORM} button[type="submit"]')
        _wait_modal_closed(page)
        wait_for_function(
            page,
            """() => document.querySelectorAll("[data-resume-direction]").length === 5""",
            timeout=15000,
        )
        custom = _direction_by_name(api_call, "数据产品经理版")
        custom_id = custom["direction_id"]
        direction_ids.append(custom_id)

        for _ in range(4):
            order = [
                item["direction_id"]
                for item in api_call("GET", "/api/resume-directions")[
                    "directions"
                ]
            ]
            if order[0] == custom_id:
                break
            expected_position = order.index(custom_id) - 1
            page.locator(
                f'[data-resume-direction="{custom_id}"] '
                '[data-action="resume-library-direction-up"]'
            ).click()
            poll_until(
                lambda position=expected_position: [
                    item["direction_id"]
                    for item in api_call(
                        "GET", "/api/resume-directions"
                    )["directions"]
                ].index(custom_id)
                == position,
                "direction should move up one step",
                timeout=10.0,
            )
        poll_until(
            lambda: api_call("GET", "/api/resume-directions")["directions"][0][
                "direction_id"
            ]
            == custom_id,
            "custom direction should move first",
            timeout=10.0,
        )
        wait_for_function(
            page,
            """(id) => {
                const first = document.querySelector("[data-resume-direction]");
                return first && first.dataset.resumeDirection === id;
            }""",
            arg=custom_id,
            timeout=10000,
        )

        # --- 3. Create a variant with explicit source/project/rule ------
        projects_a = api_call(
            "GET", f"/api/master-resumes/{source_a_id}/projects"
        )["projects"]
        alpha_key = next(
            item["project_key"]
            for item in projects_a
            if item["title"] == "Alpha"
        )
        page.locator(
            f'[data-resume-direction="{custom_id}"] '
            '[data-action="resume-library-variant-create"]'
        ).click()
        page.wait_for_selector(VARIANT_FORM, timeout=10000)
        page.select_option(
            f'{VARIANT_FORM} select[name="source_resume_id"]', source_a_id
        )
        wait_for_function(
            page,
            """({form, key}) => {
                const box = document.querySelector(
                    `${form} [data-resume-library-project][value="${key}"]`);
                return box && box.type === "checkbox";
            }""",
            arg={"form": VARIANT_FORM, "key": alpha_key},
            timeout=10000,
        )
        page.fill(f'{VARIANT_FORM} input[name="name"]', "数据产品版")
        page.check(
            f'{VARIANT_FORM} [data-resume-library-project][value="{alpha_key}"]'
        )
        page.fill(
            f'{VARIANT_FORM} input[name="rule_1"]', "先讲业务影响与指标"
        )
        page.click(f'{VARIANT_FORM} button[type="submit"]')
        _wait_modal_closed(page)
        wait_for_function(
            page,
            """(directionId) => {
                const card = document.querySelector(
                    `[data-resume-direction="${directionId}"]`);
                return card && card.hasAttribute("data-resume-variant");
            }""",
            arg=custom_id,
            timeout=15000,
        )
        variants = api_call("GET", "/api/resume-variants")["variants"]
        variant = next(
            item for item in variants if item["direction_id"] == custom_id
        )
        variant_id = variant["resume_id"]
        expect(
            variant["source_resume_id"] == source_a_id,
            "variant must bind the explicit source",
        )
        expect(
            variant["selected_projects"][0]["project_key"] == alpha_key,
            "selected project key should persist",
        )
        expect(
            variant["project_rules"][0]["text"] == "先讲业务影响与指标",
            "project rules should persist",
        )
        expect(variant["sync_mode"] == "auto", "default mode should be auto")
        detail = _variant_for(api_call, variant_id)
        expect(
            "Alpha fact" in detail["content"],
            "selected project entry should be rendered",
        )
        expect(
            "Beta fact" not in detail["content"],
            "unselected project entry should be dropped from its section",
        )

        # --- 4. Source delete is blocked while referenced ----------------
        source_in_use = _raw_request(
            base_url, "DELETE", f"/api/master-resumes/{source_a_id}"
        )
        expect(
            source_in_use[0] == 409,
            f"referenced source delete should be 409, got {source_in_use}",
        )
        expect(
            (source_in_use[1] or {}).get("detail", {}).get("code")
            == "source_in_use",
            "source delete conflict should use source_in_use",
        )
        expect(
            variant_id
            in (source_in_use[1] or {})
            .get("detail", {})
            .get("fields", {})
            .get("variant_ids", []),
            "409 should list referencing variant ids",
        )

        # --- 5. Auto sync after a source save ----------------------------
        content_a_v2 = (
            CONTENT_A.replace("E2E 版本库 Alice", "E2E 版本库 Alice v2")
            + "\nAutoSyncMarker\n"
        )
        api_call(
            "PATCH",
            f"/api/master-resumes/{source_a_id}",
            {"content": content_a_v2},
        )
        detail = _variant_for(api_call, variant_id)
        expect(detail["current_version"] == 2, "auto sync should append a version")
        expect(
            detail["sync_state"] == "current",
            "auto sync should finish current",
        )
        expect(
            "AutoSyncMarker" in detail["content"],
            "auto sync should copy non-project sections verbatim",
        )

        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(
            f'[data-resume-variant="{variant_id}"]', timeout=15000
        )
        card = page.locator(f'[data-resume-variant="{variant_id}"]')
        expect("已同步" in card.inner_text(), "variant card should show synced")

        # --- 6. Visual evidence at 1280x800 and 390x844 ------------------
        page.set_viewport_size({"width": 1280, "height": 800})
        page.evaluate("window.scrollTo(0, 0)")
        _assert_no_overflow(page, "resume library desktop 1280")
        page.screenshot(
            path=str(artifacts_dir / "resume-library-1280x800.png")
        )
        page.screenshot(
            path=str(artifacts_dir / "resume-library-1280-full.png"),
            full_page=True,
        )
        page.set_viewport_size({"width": 1440, "height": 900})

        mobile_ctx = browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True
        )
        mobile = mobile_ctx.new_page()
        mobile_errors = capture_errors(mobile)
        mobile.goto(f"{base_url}/#/resume/list", wait_until="domcontentloaded")
        mobile.wait_for_selector(
            f'[data-resume-variant="{variant_id}"]', timeout=15000
        )
        _assert_no_overflow(mobile, "resume library mobile 390")
        mobile.screenshot(
            path=str(artifacts_dir / "resume-library-390x844.png")
        )
        mobile.locator(
            f'[data-resume-variant="{variant_id}"] '
            '[data-action="resume-library-variant-edit"]'
        ).click()
        mobile.wait_for_selector(VARIANT_FORM, timeout=10000)
        _assert_no_overflow(mobile, "resume library modal mobile 390")
        mobile.screenshot(
            path=str(artifacts_dir / "resume-library-modal-390x844.png")
        )
        assert_clean_page(mobile_errors, "resume library mobile")
        mobile_ctx.close()

        # --- 7. Variant detail is read-only ------------------------------
        card.locator('[data-action="open-resume-archive"]').click()
        page.wait_for_selector("[data-variant-badge]", timeout=15000)
        expect(
            page.locator("[data-variant-readonly-note]").count() == 1,
            "variant detail must explain read-only content",
        )
        expect(
            page.locator('[data-action="edit-resume"]').count() == 0,
            "variant detail must hide body editing",
        )
        expect(
            page.locator('[data-action="rollback-resume"]').count() == 0,
            "variant detail must hide rollback",
        )
        expect(
            "AutoSyncMarker"
            in page.locator("[data-resume-sheet-doc]").inner_text(),
            "variant detail should show synced source text",
        )
        page.click('[data-action="back-resume-center"]')
        page.wait_for_selector(LIBRARY, timeout=15000)
        card = page.locator(f'[data-resume-variant="{variant_id}"]')

        # --- 8. Manual mode -> stale -> explicit sync --------------------
        card.locator('[data-action="resume-library-variant-edit"]').click()
        page.wait_for_selector(VARIANT_FORM, timeout=10000)
        page.select_option(f'{VARIANT_FORM} select[name="sync_mode"]', "manual")
        page.click(f'{VARIANT_FORM} button[type="submit"]')
        _wait_modal_closed(page)
        poll_until(
            lambda: _variant_for(api_call, variant_id)["sync_mode"] == "manual",
            "variant sync mode should switch to manual",
            timeout=10.0,
        )
        content_a_v3 = (
            content_a_v2.replace("E2E 版本库 Alice v2", "E2E 版本库 Alice v3")
            + "\nManualMarker\n"
        )
        api_call(
            "PATCH",
            f"/api/master-resumes/{source_a_id}",
            {"content": content_a_v3},
        )
        detail = _variant_for(api_call, variant_id)
        expect(
            detail["sync_state"] == "stale",
            "manual variant should mark stale after source save",
        )
        expect(
            detail["current_version"] == 2,
            "manual variant must not append a version automatically",
        )
        expect(
            "ManualMarker" not in detail["content"],
            "manual variant keeps the previous synced content",
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(
            f'[data-resume-variant="{variant_id}"]', timeout=15000
        )
        card = page.locator(f'[data-resume-variant="{variant_id}"]')
        expect(
            card.locator('[data-variant-sync-state="stale"]').count() == 1,
            "card should show the stale badge",
        )
        card.locator('[data-action="resume-library-variant-sync"]').click()
        poll_until(
            lambda: _variant_for(api_call, variant_id)["current_version"] == 3
            and _variant_for(api_call, variant_id)["sync_state"] == "current",
            "explicit sync should append v3 and return current",
            timeout=15.0,
        )
        detail = _variant_for(api_call, variant_id)
        expect(
            "ManualMarker" in detail["content"],
            "explicit sync copies the new source content",
        )
        wait_for_function(
            page,
            """(id) => {
                const card = document.querySelector(`[data-resume-variant="${id}"]`);
                return card && card.querySelector('[data-variant-sync-state="current"]');
            }""",
            arg=variant_id,
            timeout=15000,
        )

        # --- 9. Rebind mismatch -> needs_review -> fix selection ---------
        projects_b = api_call(
            "GET", f"/api/master-resumes/{source_b_id}/projects"
        )["projects"]
        gamma_key = next(
            item["project_key"]
            for item in projects_b
            if item["title"] == "Gamma"
        )
        card = page.locator(f'[data-resume-variant="{variant_id}"]')
        card.locator('[data-action="resume-library-variant-rebind"]').click()
        page.wait_for_selector(VARIANT_FORM, timeout=10000)
        page.select_option(
            f'{VARIANT_FORM} select[name="source_resume_id"]', source_b_id
        )
        wait_for_function(
            page,
            """({form, key}) => {
                const box = document.querySelector(
                    `${form} [data-resume-library-project][value="${key}"]`);
                return box && box.type === "checkbox";
            }""",
            arg={"form": VARIANT_FORM, "key": gamma_key},
            timeout=10000,
        )
        page.click(f'{VARIANT_FORM} button[type="submit"]')
        _wait_modal_closed(page)
        poll_until(
            lambda: _variant_for(api_call, variant_id)["sync_state"]
            == "needs_review",
            "rebind with unmatched project keys should need review",
            timeout=15.0,
        )
        detail = _variant_for(api_call, variant_id)
        expect(
            detail["source_resume_id"] == source_b_id,
            "explicit rebind should switch the source",
        )
        expect(
            detail["current_version"] == 3,
            "unmatched rebind must keep the previous content version",
        )
        expect(
            "ManualMarker" in detail["content"],
            "unmatched rebind must preserve the previous content",
        )
        expect(
            detail["selected_projects"][0]["project_key"] == alpha_key,
            "unmatched rebind must not silently rewrite selections",
        )
        expect(
            detail["project_rules"][0]["text"] == "先讲业务影响与指标",
            "rebind must preserve project rules",
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(
            f'[data-resume-variant="{variant_id}"]', timeout=15000
        )
        card = page.locator(f'[data-resume-variant="{variant_id}"]')
        expect(
            card.locator('[data-variant-sync-state="needs_review"]').count()
            == 1,
            "card should show needs-review badge",
        )
        card.locator('[data-action="resume-library-variant-edit"]').click()
        page.wait_for_selector(VARIANT_FORM, timeout=10000)
        page.uncheck(
            f'{VARIANT_FORM} [data-resume-library-project][value="{alpha_key}"]'
        )
        page.check(
            f'{VARIANT_FORM} [data-resume-library-project][value="{gamma_key}"]'
        )
        page.click(f'{VARIANT_FORM} button[type="submit"]')
        _wait_modal_closed(page)
        poll_until(
            lambda: _variant_for(api_call, variant_id)["sync_state"] == "current"
            and _variant_for(api_call, variant_id)["current_version"] == 4,
            "matching selection should sync from the new source",
            timeout=15.0,
        )
        detail = _variant_for(api_call, variant_id)
        expect(
            "Gamma fact" in detail["content"],
            "variant should render the new source project",
        )
        expect(
            "Alpha fact" not in detail["content"],
            "old source project should no longer appear",
        )

        # --- 10. Detach keeps content/history and unlocks source delete --
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(
            f'[data-resume-variant="{variant_id}"]', timeout=15000
        )
        card = page.locator(f'[data-resume-variant="{variant_id}"]')
        card.locator('[data-action="resume-library-variant-detach"]').click()
        poll_until(
            lambda: _variant_for(api_call, variant_id)["sync_state"]
            == "source_missing",
            "detach should mark source_missing",
            timeout=15.0,
        )
        detail = _variant_for(api_call, variant_id)
        expect(
            detail["source_resume_id"] is None,
            "detach should clear the source binding",
        )
        expect(
            detail["current_version"] == 4 and "Gamma fact" in detail["content"],
            "detach must preserve the last synced content and history",
        )
        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector(
            f'[data-resume-variant="{variant_id}"]', timeout=15000
        )
        card = page.locator(f'[data-resume-variant="{variant_id}"]')
        expect(
            card.locator('[data-variant-sync-state="source_missing"]').count()
            == 1,
            "detached card should show source_missing",
        )
        expect(
            card.locator('[data-action="resume-library-variant-sync"]').count()
            == 0,
            "detached variant should hide the sync action",
        )
        for source_id in (source_a_id, source_b_id):
            status, _ = _raw_request(
                base_url, "DELETE", f"/api/master-resumes/{source_id}"
            )
            expect(
                status == 204,
                f"detached source {source_id} should be deletable, got {status}",
            )
        expect(
            "Gamma fact" in _variant_for(api_call, variant_id)["content"],
            "variant content should survive source deletion",
        )
        assert_clean_page(errors, "resume library desktop")
    finally:
        if variant_id:
            _raw_request(
                base_url, "DELETE", f"/api/resume-variants/{variant_id}"
            )
        if existing_variant_id:
            _raw_request(
                base_url,
                "DELETE",
                f"/api/resume-variants/{existing_variant_id}",
            )
        for direction_id in direction_ids:
            _raw_request(
                base_url,
                "PATCH",
                f"/api/resume-directions/{direction_id}",
                {"archived": True},
            )
        for source_id in (source_a_id, source_b_id):
            _raw_request(
                base_url, "DELETE", f"/api/master-resumes/{source_id}"
            )


def test_workspace_variant_selection_and_pinned_version(
    page, base_url, api_call, artifacts_dir
):
    errors = capture_errors(page)
    tag = f"resume-lib-wb-{time.time_ns()}"
    source = api_call(
        "POST",
        "/api/master-resumes",
        {"title": f"E2E 版本库工作台源 {tag}", "content": WORKBENCH_CONTENT},
    )
    source_id = source["resume_id"]
    direction = api_call(
        "POST",
        "/api/resume-directions",
        {"name": f"工作台方向 {tag}", "description": "pin check"},
    )
    direction_id = direction["direction_id"]
    variant = api_call(
        "POST",
        "/api/resume-variants",
        {
            "direction_id": direction_id,
            "source_resume_id": source_id,
            "name": f"工作台方向版本 {tag}",
            "selected_projects": [],
            "project_rules": [{"text": "工作台规则"}],
            "sync_mode": "manual",
        },
    )
    variant_id = variant["resume_id"]
    job = api_call(
        "POST",
        "/api/jobs",
        {
            "title": f"E2E 版本库岗位 {tag}",
            "jd_text": (
                "招聘 Python 后端工程师，要求 FastAPI 与 Redis，"
                f"负责高并发服务端开发（{tag}）。"
            ),
            "company": "E2E 版本库公司",
            "location": "上海",
        },
    )
    job_id = job["job_id"]
    try:
        page.goto(f"{base_url}/#/workspace/{job_id}", wait_until="domcontentloaded")
        page.wait_for_selector("[data-surface-mode='optimizer']", timeout=20000)
        split_form = "[data-form='split-align']"
        if not page.locator(split_form).first.is_visible():
            page.locator("[data-wb-tab-v3='controls']").first.click()
        page.wait_for_selector(split_form, timeout=10000)
        wait_for_function(
            page,
            """({variantId}) => {
                const select = document.querySelector(
                    "[data-form='split-align'] [name='master_resume_id']");
                return select && [...select.options].some(
                    (option) => option.value === variantId);
            }""",
            arg={"variantId": variant_id},
            timeout=15000,
        )
        groups = page.eval_on_selector_all(
            f"{split_form} [name='master_resume_id'] optgroup",
            "els => els.map((el) => el.label)",
        )
        expect("主简历" in groups, f"canonical group missing: {groups}")
        expect("方向版本" in groups, f"variant group missing: {groups}")
        page.select_option(
            f"{split_form} [name='master_resume_id']", variant_id
        )
        selected_text = page.locator(
            f"{split_form} [name='master_resume_id'] option:checked"
        ).inner_text()
        expect("v1" in selected_text, f"variant option should show v1: {selected_text}")
        page.select_option(f"{split_form} [name='granularity']", "fine")
        page.click("[data-align-run]")
        poll_until(
            lambda: (
                (api_call("GET", f"/api/jobs/{job_id}") or {}).get(
                    "workbench_resume_id"
                )
                == variant_id
                and (api_call("GET", f"/api/jobs/{job_id}") or {}).get(
                    "workbench_resume_version"
                )
                == 1
            ),
            "run should pin the variant at version 1",
            timeout=30.0,
        )

        # Source changes in manual mode -> variant stale, job stays pinned.
        updated_content = WORKBENCH_CONTENT + "\n- Extra source line\n"
        api_call(
            "PATCH",
            f"/api/master-resumes/{source_id}",
            {"content": updated_content},
        )
        poll_until(
            lambda: _variant_for(api_call, variant_id)["sync_state"] == "stale",
            "manual variant should be stale after source save",
            timeout=15.0,
        )
        pinned = api_call("GET", f"/api/jobs/{job_id}")
        expect(
            pinned["workbench_resume_id"] == variant_id
            and pinned["workbench_resume_version"] == 1,
            "job pin must not move when the variant is stale",
        )

        page.reload(wait_until="domcontentloaded")
        page.wait_for_selector("[data-surface-mode='optimizer']", timeout=20000)
        if not page.locator(split_form).first.is_visible():
            page.locator("[data-wb-tab-v3='controls']").first.click()
        page.wait_for_selector(split_form, timeout=10000)
        page.wait_for_selector("[data-workbench-variant-warning]", timeout=15000)
        warning = page.locator("[data-workbench-variant-warning]").inner_text()
        expect(
            "来源已更新到 v2" in warning and "v1" in warning,
            f"stale warning should show source/saved versions: {warning}",
        )
        page.set_viewport_size({"width": 1280, "height": 800})
        page.evaluate(
            """() => {
                const warning = document.querySelector(
                    "[data-workbench-variant-warning]");
                if (warning) warning.scrollIntoView({block: "center"});
            }"""
        )
        _assert_no_overflow(page, "workspace stale variant desktop 1280")
        page.screenshot(
            path=str(artifacts_dir / "workspace-variant-stale-1280x800.png")
        )
        page.locator(
            "[data-workbench-variant-warning] "
            '[data-action="resume-library-variant-sync"]'
        ).click()
        poll_until(
            lambda: _variant_for(api_call, variant_id)["sync_state"] == "current"
            and _variant_for(api_call, variant_id)["current_version"] == 2,
            "workspace sync button should bring the variant current",
            timeout=15.0,
        )
        wait_for_function(
            page,
            "() => !document.querySelector('[data-workbench-variant-warning]')",
            timeout=15000,
        )
        pinned = api_call("GET", f"/api/jobs/{job_id}")
        expect(
            pinned["workbench_resume_id"] == variant_id
            and pinned["workbench_resume_version"] == 1,
            "job keeps the original pinned version after variant sync",
        )
        poll_until(
            lambda: (api_call("GET", f"/api/jobs/{job_id}") or {}).get(
                "alignment_status"
            )
            in ("succeeded", "failed", "canceled"),
            "alignment should reach a terminal state before cleanup",
            timeout=90.0,
        )
        synced = _variant_for(api_call, variant_id)
        expect(
            synced["current_version"] == 2
            and "Extra source line" in (synced["content"] or ""),
            "explicit workspace sync should copy the new source content",
        )
        assert_clean_page(errors, "workspace variant")
    finally:
        _raw_request(base_url, "DELETE", f"/api/jobs/{job_id}")
        _raw_request(base_url, "DELETE", f"/api/resume-variants/{variant_id}")
        _raw_request(
            base_url,
            "PATCH",
            f"/api/resume-directions/{direction_id}",
            {"archived": True},
        )
        _raw_request(base_url, "DELETE", f"/api/master-resumes/{source_id}")
