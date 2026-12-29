"""RA-INTAKE-1: static contract checks for the generic capture bookmarklet.

The bookmarklet must stay site-agnostic and privacy-bounded: no recruitment
site hardcoding, no site-specific DOM selectors, no cookie/login-state reads,
and no real pairing token checked into the repository.
"""

from __future__ import annotations

import re
from pathlib import Path

from resualign.api import parse_entry_args

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "src" / "resualign" / "static"
BOOKMARKLET = STATIC / "capture-bookmarklet.js"
COLLECTOR = REPO / "resualign-collector.user.js"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_bookmarklet_reads_selection_or_visible_body_only():
    source = _read(BOOKMARKLET)

    assert "window.getSelection" in source
    assert "document.body.innerText" in source
    assert "document.title" in source
    assert "location.href" in source
    assert "/api/capture" in source
    assert "X-ResuAlign-Token" in source
    assert 'method: "POST"' in source
    assert "JSON.stringify(payload)" in source

    # Placeholders are substituted at run time in the workbench, not in git.
    assert "__RESUALIGN_SERVER__" in source
    assert "__RESUALIGN_TOKEN__" in source


def test_bookmarklet_has_no_site_selectors_or_login_state_reads():
    source = _read(BOOKMARKLET)
    lowered = source.lower()

    forbidden = (
        "document.cookie",
        "localStorage".lower(),
        "sessionStorage".lower(),
        "document.queryselector",
        "document.queryselectorall",
        "getelementbyid",
        "innerhtml",
        "indexeddb",
        "gm_getvalue",
        "authorization",
        "bearer ",
    )
    for token in forbidden:
        assert token not in lowered, f"bookmarklet must not use {token}"

    # No recruitment-site domains / site-specific selectors are hardcoded.
    banned_sites = (
        "zhipin.com",
        "lagou.com",
        "liepin.com",
        "51job.com",
        "shixiseng.com",
        "linkedin.com",
        "indeed.com",
        "kanzhun.com",
        "maimai.cn",
        "nowcoder.com",
        "boss直聘",
        "智联招聘",
        "拉勾",
        "猎聘",
        "前程无忧",
    )
    for site in banned_sites:
        assert site not in lowered, f"bookmarklet hardcodes recruitment site {site}"

    assert len(re.findall(r"querySelector|getElementsBy|closest\(", source)) == 0


def test_bookmarklet_source_carries_no_real_token_literal():
    source = _read(BOOKMARKLET)
    # Only the placeholder is present; no long opaque token literal.
    assert source.count("__RESUALIGN_TOKEN__") == 1
    assert not re.search(r"[A-Za-z0-9_-]{40,}", source), (
        "bookmarklet must not contain a hardcoded token-shaped literal"
    )


def test_workbench_generates_bookmarklet_at_runtime_from_current_origin():
    main_js = _read(STATIC / "app" / "main.js")
    assert "/static/capture-bookmarklet.js" in main_js
    assert "__RESUALIGN_SERVER__" in main_js
    assert "__RESUALIGN_TOKEN__" in main_js
    assert "window.location.origin" in main_js
    assert "data-capture-bookmarklet" in main_js
    assert "javascript:" in main_js


def test_userscript_is_capture_first_and_local_ingest_endpoint_remains():
    assert COLLECTOR.exists(), "collector userscript must not be deleted"
    collector_source = _read(COLLECTOR)
    assert "/api/capture" in collector_source
    assert "/api/jobs/local-ingest" not in collector_source
    assert "X-ResuAlign-Token" in collector_source

    jobs_router = _read(
        REPO / "src" / "resualign" / "api" / "routers" / "jobs.py"
    )
    assert "/api/jobs/local-ingest" in jobs_router
    assert "def local_ingest(" in jobs_router


def test_userscript_stages_capture_and_links_to_confirmation_page():
    source = _read(COLLECTOR)
    assert "// @version      0.5.0" in source
    assert 'CAPTURE_PATH = "/api/capture"' in source
    assert 'SETTINGS_PATH = "/api/settings"' in source
    assert "local_ingest_token" in source
    assert "/#/capture/" in source
    assert "去确认页" in source
    assert "GM_getValue" in source
    assert "GM_setValue" in source
    assert "GM_xmlhttpRequest" in source
    assert "// @grant        GM_xmlhttpRequest" in source
    assert "// @connect      127.0.0.1" in source
    assert "// @connect      localhost" in source
    assert "@connect      *" not in source
    assert "window.getSelection" in source
    assert "application/ld+json" in source
    assert "function fetchLocalIngestToken(" in source
    assert "function autoPair(" in source
    assert "function postCapture(" in source
    assert "从工作台自动获取 Token" in source
    assert "已自动配对" in source
    assert "连接自检" in source


def test_userscript_has_no_login_state_reads_or_new_site_selectors():
    source = _read(COLLECTOR)
    lowered = source.lower()

    for token in (
        "document.cookie",
        "localstorage",
        "sessionstorage",
        "indexeddb",
        "authorization",
        "bearer ",
        "console.log",
    ):
        assert token not in lowered, f"userscript must not use {token}"

    banned_sites = (
        "zhipin.com",
        "lagou.com",
        "liepin.com",
        "51job.com",
        "linkedin.com",
        "indeed.com",
        "kanzhun.com",
        "maimai.cn",
        "nowcoder.com",
        "boss直聘",
        "智联招聘",
        "拉勾",
        "猎聘",
        "前程无忧",
    )
    for site in banned_sites:
        assert site not in lowered, f"userscript hardcodes recruitment site {site}"

    # Only the pre-existing shixiseng compatibility branch is allowed.
    assert "shixiseng" in lowered
    assert "function isshixiseng()" in lowered
    for selector in (".zhipin", ".boss-", ".lagou", ".liepin", ".51job", ".linkedin", ".indeed"):
        assert selector not in lowered


def test_userscript_source_carries_no_real_token_literal():
    source = _read(COLLECTOR)
    assert not re.search(r"""["'][A-Za-z0-9_-]{40,}["']""", source), (
        "userscript must not contain a hardcoded token-shaped literal"
    )


def test_capture_route_is_loopback_and_pairing_token_gated():
    deps = _read(REPO / "src" / "resualign" / "api" / "deps.py")
    capture_router = _read(
        REPO / "src" / "resualign" / "api" / "routers" / "capture.py"
    )

    assert "def is_loopback_host(" in deps
    assert "def get_capture_user(" in deps
    assert "non_loopback" in deps
    assert "missing_token" in deps
    assert "invalid_token" in deps
    # Loopback check precedes token check inside get_capture_user.
    capture_auth = deps[deps.index("def get_capture_user(") :]
    loopback_pos = capture_auth.index("if not is_loopback_host(host):")
    missing_pos = capture_auth.index("if not token:")
    assert loopback_pos < missing_pos

    assert "Depends(get_capture_user)" in capture_router
    assert "x_resualign_token" not in capture_router
    assert "logger.info" in capture_router
    for line in capture_router.splitlines():
        if "logger." in line and "token" in line.lower():
            raise AssertionError(f"capture logger must not touch tokens: {line}")


def test_server_default_listener_is_loopback():
    entry = parse_entry_args([], env={})
    assert entry["host"] == "127.0.0.1"
