"""Sprint 4: API tests for Kanban drag-transition semantics.

Covers the five-column canonical flow (未投递 -> 已投递 -> 面试中 ->
已拿Offer -> 放弃) driven through ``POST /api/kanban/bulk-status`` with
``expected_status`` as an optimistic lock, plus the per-row conflict
contract and idempotency-key replay semantics.

Contract note: a stale ``expected_status`` is NOT an HTTP 409. The bulk
endpoint returns HTTP 200 and reports each failed row as
``results[].status == "conflict"`` with ``updated: false`` so a mixed
batch can partially succeed. Frontend drag handlers must read
``results[].status`` (not the HTTP status code) to detect a race.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.job_library import JobLibraryStore, canonical_status
from resualign.jobs import JobRegistry
from resualign.workspace import MasterResumeStore, UserStore
from tests.conftest import fake_password

client = TestClient(app)
_auth_cache = None

# Canonical five-column flow: draft -> applied -> interview -> offer -> withdrawn.
DRAG_CHAIN = [
    ("draft", "applied"),
    ("applied", "interview"),
    ("interview", "offer"),
    ("offer", "withdrawn"),
]


@pytest.fixture(autouse=True)
def temp_stores(tmp_path):
    global _auth_cache
    saved = {
        "registry": api_module._registry,
        "users": api_module._users,
        "resumes": getattr(api_module, "_resumes", None),
        "applications": getattr(api_module, "_applications", None),
        "jobs": api_module._jobs,
        "settings_store": api_module._settings_store,
        "personal_mode": api_module._PERSONAL_MODE,
        "payloads": api_module._payloads,
    }
    db_path = tmp_path / "kanban.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = api_module.ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = api_module.SettingsStore(db_path=db_path)
    api_module._PERSONAL_MODE = False
    api_module._payloads = {}
    for limiter in (
        api_module._auth_rate_limiter,
        api_module._analyze_rate_limiter,
        api_module._import_rate_limiter,
    ):
        limiter.reset()
    _auth_cache = None
    yield
    for name, value in saved.items():
        setattr(api_module, name, value)
    _auth_cache = None


def _auth_headers() -> dict[str, str]:
    global _auth_cache
    if _auth_cache is not None:
        return _auth_cache
    client.post(
        "/api/auth/signup",
        json={"email": "kanban@example.com", "password": fake_password("123")},
    )
    token = client.post(
        "/api/auth/login",
        json={"email": "kanban@example.com", "password": fake_password("123")},
    ).json()["token"]
    _auth_cache = {"Authorization": f"Bearer {token}"}
    return _auth_cache


def _create_job(title: str = "Backend Engineer") -> dict:
    """Create one library job through the API (classification stubbed)."""
    with patch("resualign.api._classify_job", return_value={}):
        r = client.post(
            "/api/jobs",
            json={
                "title": title,
                "jd_text": f"Python backend engineer with Redis for {title}.",
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 201
    return r.json()


def _bulk(job_ids: list[str], status: str, expected_status: str | None = None,
          idempotency_key: str | None = None) -> dict:
    payload: dict = {"job_ids": job_ids, "status": status}
    if expected_status is not None:
        payload["expected_status"] = expected_status
    if idempotency_key is not None:
        payload["idempotency_key"] = idempotency_key
    r = client.post("/api/kanban/bulk-status", json=payload,
                    headers=_auth_headers())
    assert r.status_code == 200
    return r.json()


def _stored_status(job_id: str) -> str:
    return canonical_status(
        client.get(f"/api/jobs/{job_id}", headers=_auth_headers()).json()["status"]
    )


def test_kanban_five_column_drag_chain():
    job = _create_job()
    job_id = job["job_id"]
    assert canonical_status(job["status"]) == "draft"

    for expected, target in DRAG_CHAIN:
        body = _bulk([job_id], target, expected_status=expected)
        assert body["updated"] == 1
        assert body["total"] == 1
        item = body["results"][0]
        assert item["updated"] is True
        assert item["status"] == "updated"
        assert canonical_status(item["job"]["status"]) == target
        assert _stored_status(job_id) == target

    # 放弃 is the terminal column; no further transition should exist.
    assert DRAG_CHAIN[-1][1] == "withdrawn"


def test_kanban_expected_status_mismatch_reports_per_row_conflict():
    """A stale expected_status yields 200 + results[].status='conflict'."""
    stale = _create_job(title="Already Applied")
    fresh = _create_job(title="Still Draft")
    # Advance `stale` to applied, keep `fresh` on draft.
    _bulk([stale["job_id"]], "applied", expected_status="draft")

    body = _bulk(
        [stale["job_id"], fresh["job_id"]],
        "interview",
        expected_status="draft",
    )
    assert body["updated"] == 1
    assert body["total"] == 2
    by_id = {item["job_id"]: item for item in body["results"]}

    assert by_id[stale["job_id"]]["updated"] is False
    assert by_id[stale["job_id"]]["status"] == "conflict"
    assert by_id[fresh["job_id"]]["updated"] is True
    assert by_id[fresh["job_id"]]["status"] == "updated"

    # Conflicts leave the stored status untouched.
    assert _stored_status(stale["job_id"]) == "applied"
    assert _stored_status(fresh["job_id"]) == "interview"


def test_kanban_stale_drag_transition_is_conflict_and_does_not_mutate():
    """Frontend race case: dragging from an outdated column must not move the card."""
    job = _create_job()
    job_id = job["job_id"]
    _bulk([job_id], "interview", expected_status="draft")

    # Card is already interview; a stale drag still says draft.
    body = _bulk([job_id], "offer", expected_status="draft")
    item = body["results"][0]
    assert item["status"] == "conflict"
    assert item["updated"] is False
    assert _stored_status(job_id) == "interview"


def test_kanban_expected_status_without_lock_moves_any_state():
    """Without expected_status the optimistic lock is off (default drag fallback)."""
    job = _create_job()
    job_id = job["job_id"]
    _bulk([job_id], "applied", expected_status="draft")
    # No lock: a retry from an unknown client state still applies.
    body = _bulk([job_id], "offer")
    assert body["updated"] == 1
    assert _stored_status(job_id) == "offer"


def test_kanban_idempotency_key_replay_returns_cached_result():
    """Replaying an idempotency key returns the original result without re-applying."""
    job = _create_job()
    job_id = job["job_id"]
    key = "drag-transition-1"

    first = _bulk([job_id], "applied", expected_status="draft", idempotency_key=key)
    assert first["updated"] == 1
    assert _stored_status(job_id) == "applied"

    # Identical replay: same body, status unchanged.
    replay = _bulk([job_id], "applied", expected_status="draft", idempotency_key=key)
    assert replay == first
    assert _stored_status(job_id) == "applied"

    # Same key with a DIFFERENT payload still returns the original cached
    # result — the key guards the operation, not the request content.
    divergent = _bulk([job_id], "offer", idempotency_key=key)
    assert divergent == first
    assert _stored_status(job_id) == "applied"


def test_job_detail_update_accepts_application_result():
    """PATCH /api/jobs/{id} 归因字段：合法写入、非法 422、行投影透出。"""
    r = client.post(
        "/api/jobs",
        json={"title": "归因岗位", "jd_text": "JD text"},
        headers=_auth_headers(),
    )
    job_id = r.json()["job_id"]

    r = client.patch(
        f"/api/jobs/{job_id}",
        json={"application_result": "screen_pass"},
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    assert r.json()["application_result"] == "screen_pass"

    r = client.patch(
        f"/api/jobs/{job_id}",
        json={"application_result": "hired_ceo"},
        headers=_auth_headers(),
    )
    assert r.status_code == 422

    r = client.get("/api/jobs", headers=_auth_headers())
    row = next(j for j in r.json() if j["job_id"] == job_id)
    assert row["application_result"] == "screen_pass"


# --- R5: the board must write the application fact source --------------------


def _save_draft(job_id: str) -> dict:
    r = client.post(
        f"/api/jobs/{job_id}/final-draft",
        json={"draft": "定稿正文", "accepted_diff_ids": []},
        headers=_auth_headers(),
    )
    assert r.status_code == 200, r.text
    return r.json()


def _application(job_id: str) -> dict | None:
    r = client.get(f"/api/jobs/{job_id}/application", headers=_auth_headers())
    if r.status_code == 404:
        return None
    assert r.status_code == 200, r.text
    return r.json()


def _funnel_applications() -> int:
    body = client.get(
        "/api/analytics/application-funnel", headers=_auth_headers()
    ).json()
    return body["counts"]["applications"]


def test_bulk_applied_creates_unbound_application_without_draft():
    job = _create_job(title="No Draft Applied")
    body = _bulk([job["job_id"]], "applied", expected_status="draft")
    assert body["updated"] == 1

    application = _application(job["job_id"])
    assert application is not None
    assert application["version_id"] is None
    assert application["final_draft_version"] == 0
    assert application["draft_sha256"] == ""
    assert application["status"] == "applied"
    assert application["applied_at"]
    assert _funnel_applications() == 1


def test_bulk_applied_binds_the_saved_final_draft():
    job = _create_job(title="Draft Bound Applied")
    saved = _save_draft(job["job_id"])
    _bulk([job["job_id"]], "applied", expected_status="draft")

    application = _application(job["job_id"])
    assert application["version_id"] == saved["version_id"]
    assert application["final_draft_version"] == 1
    assert application["draft_sha256"] == saved["sha256"]


def test_bulk_interview_and_offer_update_the_same_application():
    job = _create_job(title="Funnel Progress")
    _bulk([job["job_id"]], "applied", expected_status="draft")
    _bulk([job["job_id"]], "interview", expected_status="applied")
    assert _application(job["job_id"])["status"] == "interview"

    _bulk([job["job_id"]], "offer", expected_status="interview")
    application = _application(job["job_id"])
    assert application["status"] == "offer"
    assert _funnel_applications() == 1  # updated, never duplicated


def test_bulk_direct_interview_creates_the_application():
    """A skipped stage still proves a delivery, so the funnel keeps up."""
    job = _create_job(title="Direct Interview")
    _bulk([job["job_id"]], "interview", expected_status="draft")

    application = _application(job["job_id"])
    assert application is not None
    assert application["status"] == "interview"
    assert _stored_status(job["job_id"]) == "interview"


def test_bulk_withdrawn_updates_existing_but_never_creates():
    delivered = _create_job(title="Delivered Then Dropped")
    never = _create_job(title="Never Delivered")
    _bulk([delivered["job_id"]], "applied", expected_status="draft")
    _bulk([delivered["job_id"]], "withdrawn", expected_status="applied")
    _bulk([never["job_id"]], "withdrawn", expected_status="draft")

    assert _application(delivered["job_id"])["status"] == "withdrawn"
    assert _application(never["job_id"]) is None
    assert _funnel_applications() == 1


def test_bulk_rejected_is_a_distinct_terminal_status():
    """B6-RA: 拒信 lands as rejected, not withdrawn, and is terminal."""
    job = _create_job(title="Rejected After Apply")
    _bulk([job["job_id"]], "applied", expected_status="draft")
    body = _bulk([job["job_id"]], "rejected", expected_status="applied")

    item = body["results"][0]
    assert item["updated"] is True
    assert canonical_status(item["job"]["status"]) == "rejected"
    assert _stored_status(job["job_id"]) == "rejected"
    job_now = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert job_now["status"] == "rejected"
    assert job_now["status_label"] == "拒信"
    assert _application(job["job_id"])["status"] == "rejected"

    # Terminal: a board move back out is a per-row conflict, not a rewrite.
    blocked = _bulk([job["job_id"]], "withdrawn")
    assert blocked["updated"] == 0
    assert blocked["results"][0]["status"] == "conflict"
    assert _stored_status(job["job_id"]) == "rejected"


def test_bulk_rejected_from_draft_is_blocked():
    """A never-delivered job cannot be marked 拒信 by a board drop."""
    job = _create_job(title="Never Delivered Rejected")
    body = _bulk([job["job_id"]], "rejected", expected_status="draft")

    item = body["results"][0]
    assert item["updated"] is False
    assert item["status"] == "conflict"
    assert _stored_status(job["job_id"]) == "draft"
    assert _application(job["job_id"]) is None
    assert _funnel_applications() == 0


def test_bulk_idempotency_replay_does_not_rewrite_the_application():
    job = _create_job(title="Replay Applied")
    key = "kanban-apply-once"

    first = _bulk(
        [job["job_id"]], "applied", expected_status="draft", idempotency_key=key
    )
    first_application = _application(job["job_id"])
    replay = _bulk(
        [job["job_id"]], "applied", expected_status="draft", idempotency_key=key
    )

    assert replay == first
    assert _application(job["job_id"]) == first_application
    assert _funnel_applications() == 1


def test_funnel_matches_board_applied_and_beyond():
    """AC4: funnel 投递数与看板「已投递及以后」岗位数同口径。"""
    applied = _create_job(title="A Applied")
    interviewed = _create_job(title="B Interviewed")
    dropped_after_apply = _create_job(title="C Dropped After Apply")
    dropped_never = _create_job(title="D Dropped Never Applied")

    _bulk([applied["job_id"]], "applied", expected_status="draft")
    _bulk([interviewed["job_id"]], "interview", expected_status="draft")
    _bulk([dropped_after_apply["job_id"]], "applied", expected_status="draft")
    _bulk(
        [dropped_after_apply["job_id"]],
        "withdrawn",
        expected_status="applied",
    )
    _bulk([dropped_never["job_id"]], "withdrawn", expected_status="draft")

    jobs = client.get("/api/jobs", headers=_auth_headers()).json()
    board_applied_and_beyond = [
        job
        for job in jobs
        if canonical_status(job["status"]) in ("applied", "interview", "offer")
        or (
            canonical_status(job["status"]) == "withdrawn"
            and (job.get("applied_at") or "").strip()
        )
    ]
    assert len(board_applied_and_beyond) == 3
    assert _funnel_applications() == len(board_applied_and_beyond)
