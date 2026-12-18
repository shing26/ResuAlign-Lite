"""ADR-0067/C: application funnel endpoint (counts + adoption rows + rates)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.job_library import JobLibraryStore
from resualign.jobs import JobRegistry
from resualign.settings_store import SettingsStore
from resualign.workspace import (
    ApplicationStore,
    MasterResumeStore,
    UserStore,
)

client = TestClient(app)


@pytest.fixture(autouse=True)
def temp_stores(tmp_path):
    saved = {
        "registry": api_module._registry,
        "users": api_module._users,
        "resumes": getattr(api_module, "_resumes", None),
        "applications": getattr(api_module, "_applications", None),
        "jobs": api_module._jobs,
        "settings": getattr(api_module, "_settings_store", None),
        "personal_mode": api_module._PERSONAL_MODE,
    }
    db_path = tmp_path / "funnel-api.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
    api_module._PERSONAL_MODE = True
    yield
    for name, value in saved.items():
        setattr(api_module, name, value)


def test_funnel_reports_counts_rows_and_rates():
    job = client.post("/api/jobs", json={"title": "后端工程师", "jd_text": "Java 后端"}).json()
    client.post(
        "/api/jobs/" + job["job_id"] + "/final-draft",
        json={"draft": "定稿正文", "accepted_diff_ids": ["d1", "d2"]},
    )
    client.post(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"channel": "官网", "applied_at": "2026-10-28"},
    )

    body = client.get("/api/analytics/application-funnel").json()
    counts = body["counts"]
    assert counts["jobs"] == 1
    assert counts["drafts"] == 1
    assert counts["versions"] == 1
    assert counts["accepted_diffs"] == 2
    assert counts["applications"] == 1

    assert len(body["applications"]) == 1
    row = body["applications"][0]
    assert row["channel"] == "官网"
    assert row["final_draft_version"] == 1
    assert row["accepted_count"] == 2
    assert row["status"] == "applied"

    rates = body["rates"]
    assert rates["draft_rate"] == 1.0
    assert rates["interview_rate"] == 0.0
    assert "样本" in body["note"]


def test_funnel_exposes_visibility_counts_empty_and_with_data():
    """B29-B (#161-A): extended counts are additive and backward compatible."""
    empty = client.get("/api/analytics/application-funnel").json()["counts"]
    assert empty["jobs"] == 0
    assert empty["aligned"] == 0
    assert empty["usable"] == 0
    assert empty["drafts"] == 0
    assert empty["versions"] == 0
    assert empty["accepted_diffs"] == 0
    assert empty["applications"] == 0
    assert empty["started"] == 0
    assert empty["reason_no_safe_rewrite"] == 0
    assert empty["reason_model_failed"] == 0
    assert empty["reason_no_gap"] == 0

    job = client.post(
        "/api/jobs", json={"title": "后端工程师", "jd_text": "Java 后端"}
    ).json()
    # Personal-mode tenant is "local"; read through the endpoint so the test
    # asserts the HTTP contract rather than internal store calls.
    api_module._jobs.save_alignment(
        "local",
        job["job_id"],
        diffs=[],
        usable_diffs=0,
        alignment_status="failed",
        alignment_reason="model_failed",
    )
    api_module._jobs.record_alignment_run("local")
    body = client.get("/api/analytics/application-funnel").json()
    counts = body["counts"]
    assert counts["jobs"] == 1
    assert counts["reason_model_failed"] == 1
    assert counts["started"] == 1
    assert counts["reason_no_safe_rewrite"] == 0
    assert counts["reason_no_gap"] == 0


def test_funnel_interview_moves_rate():
    job = client.post("/api/jobs", json={"title": "前端工程师", "jd_text": "React"}).json()
    client.post(
        "/api/jobs/" + job["job_id"] + "/final-draft",
        json={"draft": "定稿", "accepted_diff_ids": ["d1"]},
    )
    client.post("/api/jobs/" + job["job_id"] + "/application", json={"channel": "内推"})
    client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "interview", "outcome_at": "2026-11-02"},
    )
    body = client.get("/api/analytics/application-funnel").json()
    assert body["rates"]["interview_rate"] == 1.0
    assert body["applications"][0]["outcome_at"] == "2026-11-02"


def test_funnel_rejected_and_withdrawn_keep_distinct_rows_and_jobs():
    """B6-RA: the funnel outcome rejected projects 拒信, not 放弃."""
    rejected = client.post(
        "/api/jobs", json={"title": "后端工程师", "jd_text": "Java 后端"}
    ).json()
    client.post(
        "/api/jobs/" + rejected["job_id"] + "/application", json={"channel": "官网"}
    )
    client.patch(
        "/api/jobs/" + rejected["job_id"] + "/application",
        json={"status": "rejected"},
    )
    withdrawn = client.post(
        "/api/jobs", json={"title": "前端工程师", "jd_text": "React 前端"}
    ).json()
    client.post(
        "/api/jobs/" + withdrawn["job_id"] + "/application", json={"channel": "内推"}
    )
    client.patch(
        "/api/jobs/" + withdrawn["job_id"] + "/application",
        json={"status": "withdrawn"},
    )

    body = client.get("/api/analytics/application-funnel").json()
    by_id = {row["job_id"]: row for row in body["applications"]}
    assert by_id[rejected["job_id"]]["status"] == "rejected"
    assert by_id[withdrawn["job_id"]]["status"] == "withdrawn"

    assert client.get("/api/jobs/" + rejected["job_id"]).json()["status"] == "拒信"
    assert client.get("/api/jobs/" + withdrawn["job_id"]).json()["status"] == "放弃"

    review = client.get("/api/review").json()["stage_distribution"]
    assert review["rejected"] == 1
    assert review["withdrawn"] == 1


def test_funnel_after_revive_offer_to_applied_reflects_applied_status():
    """B20-B Q1/Q2/Q3/Q5: funnel reads the aligned application fact source."""
    job = client.post(
        "/api/jobs", json={"title": "后端工程师", "jd_text": "Java 后端"}
    ).json()
    client.post(
        "/api/jobs/" + job["job_id"] + "/final-draft",
        json={"draft": "定稿正文", "accepted_diff_ids": ["d1"]},
    )
    recorded = client.post(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"channel": "官网", "applied_at": "2026-11-01"},
    )
    assert recorded.status_code == 200, recorded.text
    offered = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "offer", "offer_at": "2026-11-15"},
    )
    assert offered.status_code == 200, offered.text
    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 200, revived.text

    body = client.get("/api/analytics/application-funnel").json()
    assert body["counts"]["applications"] == 1
    row = next(
        item for item in body["applications"] if item["job_id"] == job["job_id"]
    )
    assert row["status"] == "applied"
    assert row["applied_at"] == "2026-11-01"
    assert row["channel"] == "官网"
    assert body["rates"]["interview_rate"] == 0.0
    assert body["rates"]["offer_rate"] == 0.0
