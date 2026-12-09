"""B12-RA: a queued/running workbench run rejects a duplicate rerun with 409.

The user-facing stop button only hides the panel; the backend run keeps
going. A rerun must not silently start a second full pipeline (and bill a
second time) for the same library job while the first one is still in
flight.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.jobs import JobRegistry
from resualign.llm_usage import LLMUsageStore
from resualign.models import (
    DiffItem,
    GapReport,
    JDProfile,
    Report,
    ResuAlignConfig,
    TailoredResume,
)
from resualign.settings_store import SettingsStore
from resualign.workspace import (
    ApplicationStore,
    JobLibraryStore,
    MasterResumeStore,
    UserStore,
)
from tests.conftest import fake_api_key, fake_password

client = TestClient(app)
_auth_cache = None

RERUN_BLOCKED_DETAIL = "该岗位已有对齐任务在运行，请等待完成后再重跑"


def _config(api_key: str = fake_api_key("test")) -> ResuAlignConfig:
    return ResuAlignConfig(
        provider="deepseek",
        api_key=api_key,
        model="test-model",
    )


@pytest.fixture(autouse=True)
def temp_stores(tmp_path):
    global _auth_cache
    saved = {
        name: getattr(api_module, name)
        for name in (
            "_registry",
            "_users",
            "_resumes",
            "_applications",
            "_jobs",
            "_settings_store",
            "_llm_usage",
            "_session_store",
            "_PERSONAL_MODE",
            "_payloads",
        )
    }
    db_path = tmp_path / "rerun-guard.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
    api_module._llm_usage = LLMUsageStore(db_path=db_path)
    api_module._session_store = (
        api_module._workbench_service.WorkstationSessionStore()
    )
    api_module._PERSONAL_MODE = False
    api_module._payloads = {}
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
        json={"email": "rerun@example.com", "password": fake_password("123")},
    )
    token = client.post(
        "/api/auth/login",
        json={"email": "rerun@example.com", "password": fake_password("123")},
    ).json()["token"]
    _auth_cache = {"Authorization": f"Bearer {token}"}
    return _auth_cache


def _user_id() -> str:
    token = _auth_headers()["Authorization"].split(" ", 1)[1]
    return api_module._users.user_for_token(token)["user_id"]


def _create_job() -> dict:
    with patch("resualign.api._classify_job", return_value={}):
        r = client.post(
            "/api/jobs",
            json={"title": "Backend Engineer", "jd_text": "Python backend 20-30K"},
            headers=_auth_headers(),
        )
    assert r.status_code == 201
    return r.json()


def _create_resume() -> dict:
    r = client.post(
        "/api/master-resumes",
        json={"title": "Master Resume", "content": "Python developer."},
        headers=_auth_headers(),
    )
    assert r.status_code == 201
    return r.json()


def _finished_report() -> Report:
    diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="JD match",
        confidence="high",
        provenance="Python developer.",
    )
    return Report(
        score=80,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=["Redis"]),
        tailored_resume=TailoredResume(
            sections={"experience": "Built FastAPI services with Redis"},
            diffs=[diff],
        ),
        diffs=[diff],
    )


def _post_run(job_id: str, resume_id: str):
    return client.post(
        f"/api/jobs/{job_id}/workbench",
        json={"master_resume_id": resume_id},
        headers=_auth_headers(),
    )


def test_rerun_while_first_run_queued_returns_409():
    job = _create_job()
    resume = _create_resume()
    api_module._settings_store.update_settings(
        _user_id(), {"daily_llm_cap": 5}
    )

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        first = _post_run(job["job_id"], resume["resume_id"])
    assert first.status_code == 202
    first_job_id = first.json()["job_id"]
    assert (
        client.get(f"/api/jobs/{job['job_id']}", headers=_auth_headers())
        .json()["workbench_job_id"]
        == first_job_id
    )
    usage_after_first = api_module._llm_usage.get_usage(_user_id())
    assert usage_after_first["reserves"] == 1

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ), patch(
        "resualign.api._queue_job", return_value="spy-job-id"
    ) as queue_spy:
        second = _post_run(job["job_id"], resume["resume_id"])

    assert second.status_code == 409
    assert second.json()["detail"] == RERUN_BLOCKED_DETAIL
    # The rejected request must not queue anything: no daily-cap slot, no
    # second registry job.
    queue_spy.assert_not_called()
    assert len(api_module._registry) == 1
    usage_after_reject = api_module._llm_usage.get_usage(_user_id())
    assert usage_after_reject["reserves"] == usage_after_first["reserves"] == 1
    assert usage_after_reject["calls"] == 0


def test_rerun_after_first_run_finishes_queues_new_job():
    job = _create_job()
    resume = _create_resume()

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        first = _post_run(job["job_id"], resume["resume_id"])
    assert first.status_code == 202
    first_job_id = first.json()["job_id"]

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=_finished_report()
    ):
        api_module._run_job(first_job_id)
    assert api_module._registry.get(first_job_id).status == "succeeded"

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        second = _post_run(job["job_id"], resume["resume_id"])
    assert second.status_code == 202
    second_job_id = second.json()["job_id"]
    assert second_job_id != first_job_id

    updated = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert updated["workbench_job_id"] == second_job_id
    assert updated["alignment_status"] == "queued"
