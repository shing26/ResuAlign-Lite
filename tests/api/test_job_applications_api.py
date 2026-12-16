"""ADR-0067: application spine API (record / read / outcome / timeline)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.job_library import JobLibraryStore, canonical_status
from resualign.jobs import JobRegistry
from resualign.settings_store import SettingsStore
from resualign.store_base import UserStoreError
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
    db_path = tmp_path / "applications-api.db"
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


def _job() -> dict:
    response = client.post("/api/jobs", json={"title": "后端工程师", "jd_text": "Java 后端"})
    assert response.status_code == 201
    return response.json()


def _save_draft(job_id: str) -> dict:
    response = client.post(
        "/api/jobs/" + job_id + "/final-draft",
        json={"draft": "定稿正文", "accepted_diff_ids": []},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_record_without_final_draft_records_unbound_evidence():
    """A real delivery without a saved draft is recorded honestly (unbound)."""
    job = _job()
    response = client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version_id"] is None
    assert body["final_draft_version"] == 0
    assert body["draft_sha256"] == ""
    assert body["channel"] == "官网"
    assert body["status"] == "applied"

    fetched = client.get("/api/jobs/" + job["job_id"] + "/application")
    assert fetched.status_code == 200
    assert fetched.json()["final_draft_version"] == 0
    assert fetched.json()["draft_sha256"] == ""
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert job_now["status"] == "已投递"
    assert job_now["applied_at"]

    funnel = client.get("/api/analytics/application-funnel").json()
    assert funnel["counts"]["applications"] == 1


def test_record_binds_current_version():
    job = _job()
    saved = _save_draft(job["job_id"])
    response = client.post(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"channel": "官网", "applied_at": "2026-10-28"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["version_id"] == saved["version_id"]
    assert body["draft_sha256"] == saved["sha256"]
    assert body["channel"] == "官网"
    assert body["status"] == "applied"

    fetched = client.get("/api/jobs/" + job["job_id"] + "/application")
    assert fetched.status_code == 200
    assert fetched.json()["applied_at"] == "2026-10-28"
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert job_now["status"] == "已投递"
    assert job_now["applied_at"] == "2026-10-28"

    missing = client.get("/api/jobs/does-not-exist/application")
    assert missing.status_code == 404


def test_outcome_and_timeline():
    job = _job()
    _save_draft(job["job_id"])
    client.post("/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"})

    patched = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "interview", "outcome_at": "2026-11-02"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "interview"
    assert client.get("/api/jobs/" + job["job_id"]).json()["status"] == "面试中"

    timeline = client.get("/api/jobs/" + job["job_id"] + "/timeline")
    assert timeline.status_code == 200
    kinds = [event["kind"] for event in timeline.json()["events"]]
    assert "created" in kinds and "application" in kinds and "outcome" in kinds

    bad = client.patch(
        "/api/jobs/" + job["job_id"] + "/application", json={"status": "bogus"}
    )
    assert bad.status_code == 422


def test_legacy_patch_syncs_application():
    job = _job()
    _save_draft(job["job_id"])
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "applied_at": "2026-10-29"},
    )
    assert response.status_code == 200, response.text
    application = client.get("/api/jobs/" + job["job_id"] + "/application")
    assert application.status_code == 200
    assert application.json()["applied_at"] == "2026-10-29"


def test_legacy_patch_without_final_draft_syncs_unbound_application():
    """The old 记录投递 button must work even when nothing was finalized."""
    job = _job()
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "applied_at": "2026-12-01"},
    )
    assert response.status_code == 200, response.text
    application = client.get("/api/jobs/" + job["job_id"] + "/application")
    assert application.status_code == 200, application.text
    body = application.json()
    assert body["version_id"] is None
    assert body["final_draft_version"] == 0
    assert body["draft_sha256"] == ""
    assert body["applied_at"] == "2026-12-01"
    assert body["status"] == "applied"


def test_legacy_patch_returns_error_when_application_write_fails(monkeypatch):
    """A failed fact-source write must not be reported as a successful PATCH."""
    job = _job()

    def _boom(*args, **kwargs):
        raise UserStoreError("投递事实源写入失败")

    monkeypatch.setattr(api_module._jobs, "upsert_job_application", _boom)
    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "applied"}
    )
    assert response.status_code == 422
    assert "投递事实源写入失败" in response.json()["detail"]


def _application(job_id: str):
    return client.get("/api/jobs/" + job_id + "/application")


def _funnel_applications() -> int:
    body = client.get("/api/analytics/application-funnel").json()
    return body["counts"]["applications"]


def test_patch_interview_creates_application_and_matches_funnel():
    """draft → 面试中 through PATCH is a delivery fact, not just a label."""
    job = _job()
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "面试中", "applied_at": "2026-12-02"},
    )
    assert response.status_code == 200, response.text

    application = _application(job["job_id"])
    assert application.status_code == 200, application.text
    body = application.json()
    assert body["status"] == "interview"
    assert body["version_id"] is None
    assert body["final_draft_version"] == 0
    assert body["draft_sha256"] == ""
    assert body["applied_at"] == "2026-12-02"
    assert body["outcome_at"]
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "interview"
    # One delivery, one row: applied_at + status in the same PATCH write once.
    assert _funnel_applications() == 1


def test_patch_offer_updates_the_existing_application():
    """applied → 已拿Offer through PATCH advances the same application."""
    job = _job()
    assert (
        client.patch(
            "/api/jobs/" + job["job_id"], json={"status": "applied"}
        ).status_code
        == 200
    )
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "已拿Offer", "offer_at": "2026-12-05"},
    )
    assert response.status_code == 200, response.text

    application = _application(job["job_id"])
    assert application.status_code == 200, application.text
    body = application.json()
    assert body["status"] == "offer"
    assert body["outcome_at"]
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "offer"
    assert _funnel_applications() == 1


def test_patch_withdrawn_never_creates_an_application():
    """draft → 放弃 is not a delivery; no application may be invented."""
    job = _job()
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "放弃", "rejected_at": "2026-12-06"},
    )
    assert response.status_code == 200, response.text
    assert _application(job["job_id"]).status_code == 404
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert _funnel_applications() == 0


def test_funnel_rejected_marks_job_rejected_not_withdrawn():
    """B6-RA: 拒信 is its own projection, never 放弃."""
    job = _job()
    client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    response = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "rejected", "outcome_at": "2026-12-07"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "rejected"

    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert job_now["status"] == "拒信"
    assert job_now["status_label"] == "拒信"
    assert canonical_status(job_now["status"]) == "rejected"

    row = client.get("/api/analytics/application-funnel").json()["applications"][0]
    assert row["status"] == "rejected"


def test_funnel_withdrawn_keeps_job_withdrawn():
    """The two terminal outcomes never share a label."""
    job = _job()
    client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    response = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "withdrawn", "outcome_at": "2026-12-07"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "withdrawn"

    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert job_now["status"] == "放弃"
    assert canonical_status(job_now["status"]) == "withdrawn"


def test_patch_rejected_syncs_the_existing_application():
    """PATCH 拒信 mirrors 放弃: update the fact source, never create one."""
    job = _job()
    assert (
        client.patch(
            "/api/jobs/" + job["job_id"], json={"status": "applied"}
        ).status_code
        == 200
    )
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "拒信", "rejected_at": "2026-12-07"},
    )
    assert response.status_code == 200, response.text

    application = _application(job["job_id"])
    assert application.status_code == 200, application.text
    assert application.json()["status"] == "rejected"
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "rejected"
    assert job_now["rejected_at"] == "2026-12-07"
    assert _funnel_applications() == 1


def test_rejected_application_is_terminal_for_outcome_patch():
    """B6-RA AC4: the outcome PATCH cannot leave rejected without a revive."""
    job = _job()
    client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    rejected = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "rejected", "outcome_at": "2026-12-07"},
    )
    assert rejected.status_code == 200, rejected.text

    for status in ("applied", "interview", "offer", "withdrawn"):
        response = client.patch(
            "/api/jobs/" + job["job_id"] + "/application",
            json={"status": status},
        )
        assert response.status_code == 422, (status, response.text)
        assert "terminal" in response.json()["detail"]

    application = _application(job["job_id"]).json()
    assert application["status"] == "rejected"
    assert application["outcome_at"] == "2026-12-07"
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "rejected"

    again = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "rejected"},
    )
    assert again.status_code == 200, again.text


def test_revive_rejected_job_to_applied_aligns_application():
    """Issue #224: revive 到已投递后事实源不能停在 rejected."""
    job = _job()
    client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    rejected = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "rejected", "outcome_at": "2026-12-07"},
    )
    assert rejected.status_code == 200, rejected.text

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 200, revived.text
    assert canonical_status(revived.json()["status"]) == "applied"
    application = _application(job["job_id"]).json()
    assert application["status"] == "applied"

    interview = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "interview"},
    )
    assert interview.status_code == 200, interview.text
    assert interview.json()["status"] == "interview"
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "interview"


def test_patch_rejected_on_draft_is_rejected_and_creates_nothing():
    """draft → 拒信 has no delivery fact: 422, no application, status intact."""
    job = _job()
    response = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "拒信", "rejected_at": "2026-12-07"},
    )
    assert response.status_code == 422, response.text
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "draft"


def test_patch_rejected_sync_failure_returns_error(monkeypatch):
    """PATCH 拒信 must fail loudly when the fact source cannot be written."""
    job = _job()
    assert (
        client.patch(
            "/api/jobs/" + job["job_id"], json={"status": "applied"}
        ).status_code
        == 200
    )

    def _boom(*args, **kwargs):
        raise UserStoreError("投递事实源写入失败")

    monkeypatch.setattr(
        api_module._jobs, "sync_job_application_status", _boom
    )
    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "拒信"}
    )
    assert response.status_code == 422
    assert "投递事实源写入失败" in response.json()["detail"]


def test_job_list_filter_matches_rejected_by_label_and_canonical():
    """status=拒信 and status=rejected both hit the same row (B6-RA AC3)."""
    rejected = _job()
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
        "/api/jobs/" + withdrawn["job_id"] + "/application", json={"channel": "官网"}
    )
    client.patch(
        "/api/jobs/" + withdrawn["job_id"] + "/application",
        json={"status": "withdrawn"},
    )

    by_label = client.get("/api/jobs?status=拒信").json()
    by_canonical = client.get("/api/jobs?status=rejected").json()
    assert [item["job_id"] for item in by_label] == [rejected["job_id"]]
    assert [item["job_id"] for item in by_canonical] == [rejected["job_id"]]
    assert [item["job_id"] for item in client.get("/api/jobs?status=放弃").json()] == [
        withdrawn["job_id"]
    ]


def test_patch_interview_sync_failure_returns_error(monkeypatch):
    """Interview/offer PATCH must fail loudly when the fact source fails."""
    job = _job()

    def _boom(*args, **kwargs):
        raise UserStoreError("投递事实源写入失败")

    monkeypatch.setattr(
        api_module._jobs, "sync_job_application_status", _boom
    )
    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "面试中"}
    )
    assert response.status_code == 422
    assert "投递事实源写入失败" in response.json()["detail"]


def test_revive_never_delivered_withdrawn_to_applied_is_rejected():
    """Issue #226 (Q1=A): revive must not fabricate an application."""
    job = _job()
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "withdrawn", "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert _application(job["job_id"]).status_code == 404

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 422, revived.text
    detail = revived.json()["detail"]
    assert "从未投递" in detail
    assert "不能重新打开" in detail
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert not job_now["applied_at"]
    assert job_now["rejected_at"] == "2026-12-01"


def test_revive_never_delivered_withdrawn_to_interview_is_rejected():
    """Issue #226 (Q1=A): the same guard covers revive → interview."""
    job = _job()
    _save_draft(job["job_id"])
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "withdrawn", "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert _application(job["job_id"]).status_code == 404

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "interview", "revive": True},
    )
    assert revived.status_code == 422, revived.text
    detail = revived.json()["detail"]
    assert "从未投递" in detail
    assert "不能重新打开" in detail
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert not job_now["applied_at"]
    assert job_now["rejected_at"] == "2026-12-01"
    # A saved final draft must not create a legacy applied snapshot either.
    assert api_module._jobs.list_application_snapshots(
        "local", job["job_id"]
    ) == []


@pytest.mark.parametrize("target", ["applied", "interview"])
def test_revive_delivered_withdrawn_keeps_existing_application(target):
    """Issue #226 (Q4=A): a real delivery is still allowed to revive."""
    job = _job()
    recorded = client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    assert recorded.status_code == 200, recorded.text
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "withdrawn"},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": target, "revive": True},
    )
    assert revived.status_code == 200, revived.text
    assert canonical_status(revived.json()["status"]) == target
    assert _application(job["job_id"]).status_code == 200
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


# --- B20-A (item 1): never-delivered withdrawn/rejected must not fabricate delivery ---


def test_patch_non_revive_withdrawn_to_applied_never_delivered_is_rejected():
    """B20-A AC1/AC2: non-revive applied on an undelivered withdrawn job is 422."""
    job = _job()
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "withdrawn", "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert _application(job["job_id"]).status_code == 404

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "applied"}
    )
    assert response.status_code == 422, response.text
    body = response.json()
    assert "detail" in body
    assert "从未投递" in body["detail"]
    assert "记录投递" in body["detail"]
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    assert api_module._jobs.list_job_applications("local") == []
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert not job_now["applied_at"]
    assert job_now["rejected_at"] == "2026-12-01"


def test_patch_non_revive_withdrawn_to_applied_never_delivered_leaves_no_snapshot():
    """B20-A AC1/AC2: rejection happens before persistence, so no snapshot row."""
    job = _job()
    _save_draft(job["job_id"])
    assert api_module._jobs.list_application_snapshots(
        "local", job["job_id"]
    ) == []
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "withdrawn", "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "applied"}
    )
    assert response.status_code == 422, response.text
    assert "从未投递" in response.json()["detail"]
    assert "记录投递" in response.json()["detail"]
    assert api_module._jobs.list_application_snapshots(
        "local", job["job_id"]
    ) == []
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert not job_now["applied_at"]
    assert job_now["rejected_at"] == "2026-12-01"


def test_patch_applied_at_only_on_never_delivered_withdrawn_is_rejected():
    """B20-A AC1/AC2 (Q2=A): applied_at-only must not imply a delivery."""
    job = _job()
    _save_draft(job["job_id"])
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "withdrawn", "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"applied_at": "2026-11-01"}
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert "从未投递" in detail
    assert "记录投递" in detail
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    assert api_module._jobs.list_job_applications("local") == []
    assert api_module._jobs.list_application_snapshots(
        "local", job["job_id"]
    ) == []
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert not job_now["applied_at"]
    assert job_now["rejected_at"] == "2026-12-01"


@pytest.mark.parametrize(
    ("withdrawn_status", "target"),
    [
        ("withdrawn", "已投递"),
        ("放弃", "applied"),
        ("放弃", "已投递"),
        ("withdrawn", "面试中"),
    ],
)
def test_patch_non_revive_withdrawn_to_applied_alias_is_rejected(
    withdrawn_status, target
):
    """B20-A AC1: canonical aliases take the same 422 guard path."""
    job = _job()
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": withdrawn_status, "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": target}
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert "从未投递" in detail
    assert "记录投递" in detail
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    assert api_module._jobs.list_job_applications("local") == []
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert not job_now["applied_at"]
    assert job_now["rejected_at"] == "2026-12-01"


@pytest.mark.parametrize("payload", [{"applied_at": None}, {"applied_at": ""}])
def test_patch_applied_at_clear_on_never_delivered_withdrawn_is_allowed(payload):
    """B20-A AC5: clearing applied_at is not a delivery and stays allowed."""
    job = _job()
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "withdrawn", "rejected_at": "2026-12-01"},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    response = client.patch("/api/jobs/" + job["job_id"], json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["applied_at"] is None
    assert _application(job["job_id"]).status_code == 404
    assert _funnel_applications() == 0
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert job_now["rejected_at"] == "2026-12-01"


def test_patch_dirty_rejected_without_application_is_rejected():
    """B20-A Q3=A: rejected dirty data without a delivery fact gets the same guard."""
    import sqlite3

    job = _job()
    _save_draft(job["job_id"])
    api_module._jobs.update_job(
        "local", job["job_id"], status="withdrawn", rejected_at="2026-12-01"
    )
    with sqlite3.connect(api_module._jobs.db_path) as conn:
        conn.execute(
            "UPDATE library_jobs SET status = 'rejected' WHERE job_id = ?",
            (job["job_id"],),
        )
        conn.commit()
    assert _application(job["job_id"]).status_code == 404

    for payload in ({"status": "applied"}, {"applied_at": "2026-11-01"}):
        response = client.patch("/api/jobs/" + job["job_id"], json=payload)
        assert response.status_code == 422, (payload, response.text)
        detail = response.json()["detail"]
        assert "从未投递" in detail
        assert "记录投递" in detail
        assert _application(job["job_id"]).status_code == 404
        assert _funnel_applications() == 0
        assert api_module._jobs.list_job_applications("local") == []
        assert api_module._jobs.list_application_snapshots(
            "local", job["job_id"]
        ) == []
        job_now = client.get("/api/jobs/" + job["job_id"]).json()
        assert canonical_status(job_now["status"]) == "rejected"
        assert not job_now["applied_at"]
        assert job_now["rejected_at"] == "2026-12-01"


# --- B20-A AC4: delivered controls stay unchanged ---


def test_patch_non_revive_delivered_withdrawn_to_applied_stays_append_only():
    """B20-A AC4 (Q3=A): with an application fact the legacy path stays 200."""
    job = _job()
    recorded = client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    assert recorded.status_code == 200, recorded.text
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "withdrawn"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert _funnel_applications() == 1

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "applied"}
    )
    assert response.status_code == 200, response.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert _application(job["job_id"]).status_code == 200
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


def test_patch_applied_at_only_delivered_withdrawn_stays_allowed():
    """B20-A AC4: applied_at-only on a delivered withdrawn job stays 200."""
    job = _job()
    recorded = client.post(
        "/api/jobs/" + job["job_id"] + "/application", json={"channel": "官网"}
    )
    assert recorded.status_code == 200, recorded.text
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "withdrawn"},
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert _funnel_applications() == 1

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"applied_at": "2026-11-02"}
    )
    assert response.status_code == 200, response.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert job_now["applied_at"] == "2026-11-02"
    assert _application(job["job_id"]).status_code == 200
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


# --- B20-B (item 2): delivered revive -> applied aligns the application fact source ---


def _record_then_withdraw(
    job_id: str,
    *,
    applied_at: str = "2026-11-01",
    channel: str = "官网",
    outcome_at: str = "2026-11-20",
) -> None:
    recorded = client.post(
        "/api/jobs/" + job_id + "/application",
        json={"channel": channel, "applied_at": applied_at},
    )
    assert recorded.status_code == 200, recorded.text
    withdrawn = client.patch(
        "/api/jobs/" + job_id + "/application",
        json={"status": "withdrawn", "outcome_at": outcome_at},
    )
    assert withdrawn.status_code == 200, withdrawn.text


def test_revive_delivered_withdrawn_to_applied_aligns_application_and_keeps_facts():
    """B20-B Q1/Q2/Q3/Q5: revive withdrawn -> applied aligns fact source."""
    job = _job()
    _save_draft(job["job_id"])
    _record_then_withdraw(job["job_id"])

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 200, revived.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "applied"
    assert job_now["applied_at"] == "2026-11-01"

    application = _application(job["job_id"])
    assert application.status_code == 200, application.text
    body = application.json()
    assert body["status"] == "applied"
    assert body["applied_at"] == "2026-11-01"
    assert body["outcome_at"] == "2026-11-20"
    assert body["channel"] == "官网"
    assert body["final_draft_version"] == 1
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


def test_revive_delivered_offer_to_applied_aligns_application_and_keeps_facts():
    """B20-B Q1/Q2/Q3: revive offer -> applied aligns fact source."""
    job = _job()
    _save_draft(job["job_id"])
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
    offer_app = _application(job["job_id"]).json()
    assert offer_app["status"] == "offer"
    outcome_at = offer_app["outcome_at"]
    assert outcome_at

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 200, revived.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "applied"
    assert job_now["applied_at"] == "2026-11-01"
    assert job_now["offer_at"] == "2026-11-15"

    body = _application(job["job_id"]).json()
    assert body["status"] == "applied"
    assert body["applied_at"] == "2026-11-01"
    assert body["outcome_at"] == outcome_at
    assert body["channel"] == "官网"
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


def test_revive_rejected_to_applied_keeps_original_applied_at_and_channel():
    """B20-B Q3/Q5: #224 status alignment keeps the original delivery facts."""
    job = _job()
    _save_draft(job["job_id"])
    recorded = client.post(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"channel": "官网", "applied_at": "2026-11-01"},
    )
    assert recorded.status_code == 200, recorded.text
    rejected = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "rejected", "outcome_at": "2026-12-07"},
    )
    assert rejected.status_code == 200, rejected.text

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 200, revived.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "applied"
    assert job_now["applied_at"] == "2026-11-01"

    body = _application(job["job_id"]).json()
    assert body["status"] == "applied"
    assert body["applied_at"] == "2026-11-01"
    assert body["outcome_at"] == "2026-12-07"
    assert body["channel"] == "官网"


def test_revive_applied_with_explicit_applied_at_updates_both_job_and_application():
    """B20-B Q3: an explicit applied_at still overrides both projections."""
    job = _job()
    _save_draft(job["job_id"])
    _record_then_withdraw(job["job_id"])

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True, "applied_at": "2026-10-01"},
    )
    assert revived.status_code == 200, revived.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert job_now["applied_at"] == "2026-10-01"

    body = _application(job["job_id"]).json()
    assert body["status"] == "applied"
    assert body["applied_at"] == "2026-10-01"
    assert body["channel"] == "官网"


def test_revive_delivered_withdrawn_to_interview_keeps_application_aligned():
    """B20-B Q2 regression: revive -> interview was already aligned."""
    job = _job()
    recorded = client.post(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"channel": "官网", "applied_at": "2026-11-01"},
    )
    assert recorded.status_code == 200, recorded.text
    withdrawn = client.patch(
        "/api/jobs/" + job["job_id"] + "/application",
        json={"status": "withdrawn", "outcome_at": "2026-11-20"},
    )
    assert withdrawn.status_code == 200, withdrawn.text

    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "interview", "revive": True},
    )
    assert revived.status_code == 200, revived.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "interview"

    body = _application(job["job_id"]).json()
    assert body["status"] == "interview"
    assert body["applied_at"] == "2026-11-01"
    assert body["outcome_at"] == "2026-11-20"
    assert body["channel"] == "官网"


def test_patch_non_revive_delivered_withdrawn_to_applied_keeps_terminal_status_and_date():
    """B20-B Q2/Q3/Q5: the non-revive append-only control keeps terminal facts."""
    job = _job()
    _save_draft(job["job_id"])
    _record_then_withdraw(job["job_id"])

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "applied"}
    )
    assert response.status_code == 200, response.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "withdrawn"
    assert job_now["applied_at"] == "2026-11-01"

    body = _application(job["job_id"]).json()
    assert body["status"] == "withdrawn"
    assert body["applied_at"] == "2026-11-01"
    assert body["channel"] == "官网"
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


def test_patch_non_revive_delivered_offer_to_applied_keeps_offer_status_and_facts():
    """B20-B Q2/Q3/Q5: non-revive offer append-only keeps offer facts."""
    job = _job()
    _save_draft(job["job_id"])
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
    outcome_at = _application(job["job_id"]).json()["outcome_at"]

    response = client.patch(
        "/api/jobs/" + job["job_id"], json={"status": "applied"}
    )
    assert response.status_code == 200, response.text
    job_now = client.get("/api/jobs/" + job["job_id"]).json()
    assert canonical_status(job_now["status"]) == "offer"
    assert job_now["applied_at"] == "2026-11-01"
    assert job_now["offer_at"] == "2026-11-15"

    body = _application(job["job_id"]).json()
    assert body["status"] == "offer"
    assert body["applied_at"] == "2026-11-01"
    assert body["outcome_at"] == outcome_at
    assert body["channel"] == "官网"
    assert len(api_module._jobs.list_job_applications("local")) == 1
    assert _funnel_applications() == 1


def test_revive_delivered_withdrawn_to_applied_timeline_has_no_stale_outcome():
    """B20-B consumer: timeline drops the stale terminal outcome and date."""
    job = _job()
    _save_draft(job["job_id"])
    _record_then_withdraw(job["job_id"])
    revived = client.patch(
        "/api/jobs/" + job["job_id"],
        json={"status": "applied", "revive": True},
    )
    assert revived.status_code == 200, revived.text

    timeline = client.get("/api/jobs/" + job["job_id"] + "/timeline")
    assert timeline.status_code == 200, timeline.text
    events = timeline.json()["events"]
    assert not [event for event in events if event["kind"] == "outcome"]
    application_events = [
        event for event in events if event["kind"] == "application"
    ]
    assert len(application_events) == 1
    assert "2026-11-01" in application_events[0]["detail"]
    assert "官网" in application_events[0]["detail"]
