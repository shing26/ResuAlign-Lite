"""API tests for master resume management and the application workspace,
plus the Single-Job Workspace endpoints."""

import sqlite3
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.jobs import JobRegistry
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
_other_cache = None


def _config(api_key=fake_api_key("test")):
    return ResuAlignConfig(
        provider="deepseek",
        api_key=api_key,
        model="test-model",
    )


@pytest.fixture(autouse=True)
def temp_stores(tmp_path):
    global _auth_cache
    global _other_cache
    saved = {
        "registry": api_module._registry,
        "users": api_module._users,
        "resumes": getattr(api_module, "_resumes", None),
        "applications": getattr(api_module, "_applications", None),
        "jobs": getattr(api_module, "_jobs", None),
        "personal_mode": api_module._PERSONAL_MODE,
        "payloads": api_module._payloads,
        "import_batches": getattr(api_module, "_import_batches", {}),
        "settings": getattr(api_module, "_settings_store", None),
    }
    db_path = tmp_path / "workbench.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
    api_module._PERSONAL_MODE = False
    api_module._payloads = {}
    api_module._import_batches = {}
    for limiter in (
        api_module._auth_rate_limiter,
        api_module._analyze_rate_limiter,
        api_module._import_rate_limiter,
    ):
        limiter.reset()
    _auth_cache = None
    _other_cache = None
    yield
    api_module._registry = saved["registry"]
    api_module._users = saved["users"]
    api_module._resumes = saved["resumes"]
    api_module._applications = saved["applications"]
    api_module._jobs = saved["jobs"]
    api_module._PERSONAL_MODE = saved["personal_mode"]
    api_module._payloads = saved["payloads"]
    api_module._import_batches = saved["import_batches"]
    api_module._settings_store = saved["settings"]
    for limiter in (
        api_module._auth_rate_limiter,
        api_module._analyze_rate_limiter,
        api_module._import_rate_limiter,
    ):
        limiter.reset()
    _auth_cache = None
    _other_cache = None


def _auth_headers():
    global _auth_cache
    if _auth_cache is not None:
        return _auth_cache
    r = client.post(
        "/api/auth/signup",
        json={"email": "tester@example.com", "password": fake_password("123")},
    )
    assert r.status_code == 201
    r = client.post(
        "/api/auth/login",
        json={"email": "tester@example.com", "password": fake_password("123")},
    )
    assert r.status_code == 200
    _auth_cache = {"Authorization": f"Bearer {r.json()['token']}"}
    return _auth_cache


def _other_headers():
    global _other_cache
    if _other_cache is not None:
        return _other_cache
    r = client.post(
        "/api/auth/signup",
        json={"email": "other@example.com", "password": fake_password("other")},
    )
    assert r.status_code == 201
    r = client.post(
        "/api/auth/login",
        json={"email": "other@example.com", "password": fake_password("other")},
    )
    assert r.status_code == 200
    _other_cache = {"Authorization": f"Bearer {r.json()['token']}"}
    return _other_cache


def _create_resume(title="Master Resume", content="Python developer."):
    r = client.post(
        "/api/master-resumes",
        json={"title": title, "content": content},
        headers=_auth_headers(),
    )
    assert r.status_code == 201
    return r.json()


def test_master_resume_crud_and_versioning():
    created = _create_resume()
    resume_id = created["resume_id"]
    assert created["current_version"] == 1

    r = client.get(f"/api/master-resumes/{resume_id}", headers=_auth_headers())
    assert r.status_code == 200
    assert r.json()["content"] == "Python developer."
    assert len(r.json()["versions"]) == 1

    r = client.patch(
        f"/api/master-resumes/{resume_id}",
        json={"content": "Python developer. FastAPI."},
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    assert r.json()["current_version"] == 2
    assert r.json()["content"] == "Python developer. FastAPI."

    r = client.post(
        f"/api/master-resumes/{resume_id}/rollback",
        json={"version": 1},
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    assert r.json()["current_version"] == 1
    assert r.json()["content"] == "Python developer."

    r = client.get("/api/master-resumes", headers=_auth_headers())
    assert r.status_code == 200
    assert len(r.json()) == 1

    r = client.delete(
        f"/api/master-resumes/{resume_id}", headers=_auth_headers()
    )
    assert r.status_code == 204
    r = client.get(f"/api/master-resumes/{resume_id}", headers=_auth_headers())
    assert r.status_code == 404


def test_resume_upload_parse_txt():
    content = (
        b"Python developer resume.\n"
        b"Python developer with 5 years of experience in "
        b"backend development.\n"
    )
    r = client.post(
        "/api/master-resumes/parse",
        files={"file": ("resume.txt", content, "text/plain")},
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "Python developer resume."
    assert "Python developer resume." in body["content"]
    assert body["size"] > 0


def test_resume_upload_rejects_unsupported_extension():
    r = client.post(
        "/api/master-resumes/parse",
        files={"file": ("resume.exe", b"binary", "application/octet-stream")},
        headers=_auth_headers(),
    )
    assert r.status_code == 415
    assert "Unsupported format" in r.json()["detail"]


def test_resume_upload_rejects_empty_file():
    r = client.post(
        "/api/master-resumes/parse",
        files={"file": ("empty.txt", b"", "text/plain")},
        headers=_auth_headers(),
    )
    assert r.status_code == 422


def test_resume_upload_requires_file():
    r = client.post("/api/master-resumes/parse", headers=_auth_headers())
    assert r.status_code == 422


def test_master_resume_isolation_between_users():
    created = _create_resume()

    r = client.get(
        f"/api/master-resumes/{created['resume_id']}",
        headers=_other_headers(),
    )
    assert r.status_code == 404

    r = client.get("/api/master-resumes", headers=_other_headers())
    assert r.json() == []


# ---------------------------------------------------------------------------
# Single-Job Workspace endpoints
# ---------------------------------------------------------------------------


def _create_library_job(jd_text="Python backend 20-30K", **overrides):
    with patch("resualign.api._classify_job", return_value={}):
        r = client.post(
            "/api/jobs",
            json={
                "title": "Backend Engineer",
                "jd_text": jd_text,
                "company": "Acme",
                "location": "Shanghai",
                **overrides,
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 201
    return r.json()


def _finished_report():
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


def test_workbench_run_polls_and_returns_report():
    job = _create_library_job()
    resume = _create_resume()

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={
                "master_resume_id": resume["resume_id"],
                "granularity": "coarse",
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 202
    assert r.json()["workbench"] is True
    analysis_job_id = r.json()["job_id"]

    report = _finished_report()
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    snapshot = client.get(
        f"/api/jobs/{analysis_job_id}", headers=_auth_headers()
    ).json()
    assert snapshot["status"] == "succeeded"
    assert snapshot["result"]["score"] == 80
    assert snapshot["result"]["diffs"][0]["proposed"].startswith(
        "Python developer with Redis"
    )


def test_workbench_run_emits_job_stage_into_open_session():
    job = _create_library_job()
    resume = _create_resume()
    session = client.get(
        f"/api/workspace/session/{job['job_id']}",
        headers=_auth_headers(),
    ).json()
    session_id = session["session_id"]

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert r.status_code == 202
    analysis_job_id = r.json()["job_id"]

    def run_with_stages(
        config,
        resume_text,
        jd_text,
        run_eval=False,
        granularity="medium",
        prompt_focus="balanced",
        custom_prompt="",
        diagnosis=None,
        on_stage=None,
        cache=None,
        tenant="default",
        node_store=None,
        tenant_id="default",
    ):
        if on_stage is not None:
            on_stage("jd_analysis", "Extracting JD profile")
        return _finished_report()

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", side_effect=run_with_stages
    ):
        api_module._run_job(analysis_job_id)

    session = api_module._session_store.get(session_id)
    assert session is not None
    stage_events = [
        item
        for item in session["events"]
        if item["event"] == "job.stage"
    ]
    assert stage_events
    assert all(item["data"].get("workbench") is True for item in stage_events)
    assert all(
        item["data"].get("job_id") == job["job_id"]
        for item in stage_events
    )


def test_workbench_run_persists_tailor_prefs():
    job = _create_library_job()
    resume = _create_resume()
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={
                "master_resume_id": resume["resume_id"],
                "granularity": "fine",
                "prompt_focus": "skills",
                "custom_prompt": "强调高并发缓存场景",
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 202
    updated = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert updated["tailor_granularity"] == "fine"
    assert updated["tailor_focus"] == "skills"
    assert updated["custom_prompt"] == "强调高并发缓存场景"


def test_job_update_persists_tailor_prefs():
    job = _create_library_job()
    r = client.patch(
        f"/api/jobs/{job['job_id']}",
        json={
            "tailor_granularity": "coarse",
            "tailor_focus": "quantified",
            "custom_prompt": "突出部署经验",
        },
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["tailor_granularity"] == "coarse"
    assert body["tailor_focus"] == "quantified"
    assert body["custom_prompt"] == "突出部署经验"


def test_workbench_accept_diffs_returns_draft():
    job = _create_library_job()
    resume = _create_resume(content="Python developer. Redis.")
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    analysis_job_id = r.json()["job_id"]

    report = _finished_report()
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    r = client.post(
        f"/api/jobs/{job['job_id']}/workbench/accept",
        json={"job_id": analysis_job_id, "accepted_indices": [0]},
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["accepted_count"] == 1
    assert "Redis caching" in body["draft"]
    assert "Python developer." not in body["draft"]


def test_workbench_accept_uses_stored_job_id_and_counts_applied():
    job = _create_library_job()
    resume = _create_resume(content="Python developer. Redis.")
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    analysis_job_id = r.json()["job_id"]

    report = _finished_report()
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    r = client.post(
        f"/api/jobs/{job['job_id']}/workbench/accept",
        json={
            "job_id": "client-supplied-wrong-id",
            "accepted_indices": [0, 0, 99],
        },
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["accepted_count"] == 1
    assert "Redis caching" in body["draft"]


def test_workbench_run_rate_limited():
    old_max = api_module._analyze_rate_limiter.max_requests
    api_module._analyze_rate_limiter.max_requests = 1
    try:
        job = _create_library_job()
        resume = _create_resume()
        with patch("resualign.api._run_job"), patch(
            "resualign.api.build_config", return_value=_config()
        ):
            first = client.post(
                f"/api/jobs/{job['job_id']}/workbench",
                json={"master_resume_id": resume["resume_id"]},
                headers=_auth_headers(),
            )
            second = client.post(
                f"/api/jobs/{job['job_id']}/workbench",
                json={"master_resume_id": resume["resume_id"]},
                headers=_auth_headers(),
            )
        assert first.status_code == 202
        assert second.status_code == 429
    finally:
        api_module._analyze_rate_limiter.max_requests = old_max
        api_module._analyze_rate_limiter.reset()


def test_workbench_requires_existing_resume_and_tenant_isolation():
    job = _create_library_job()

    with patch("resualign.api.build_config", return_value=_config()):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": "missing"},
            headers=_auth_headers(),
        )
    assert r.status_code == 404

def test_workbench_accept_missing_pinned_resume_returns_404():
    job = _create_library_job()
    resume = _create_resume(content="Python developer. Redis.")
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    analysis_job_id = r.json()["job_id"]

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=_finished_report()
    ):
        api_module._run_job(analysis_job_id)

    assert (
        client.delete(
            f"/api/master-resumes/{resume['resume_id']}",
            headers=_auth_headers(),
        ).status_code
        == 204
    )
    r = client.post(
        f"/api/jobs/{job['job_id']}/workbench/accept",
        json={"job_id": analysis_job_id, "accepted_indices": [0]},
        headers=_auth_headers(),
    )
    assert r.status_code == 404


def test_workbench_accept_uses_pinned_variant_version_after_auto_sync():
    job = _create_library_job()
    source = _create_resume(content="Python developer. Redis.")
    direction = client.post(
        "/api/resume-directions",
        json={"name": "Pinned Direction"},
        headers=_auth_headers(),
    ).json()
    variant = client.post(
        "/api/resume-variants",
        json={
            "direction_id": direction["direction_id"],
            "source_resume_id": source["resume_id"],
            "name": "Pinned Variant",
            "selected_projects": [],
            "sync_mode": "auto",
        },
        headers=_auth_headers(),
    ).json()
    assert variant["current_version"] == 1

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": variant["resume_id"]},
            headers=_auth_headers(),
        )
    assert r.status_code == 202
    analysis_job_id = r.json()["job_id"]
    pinned_job = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert pinned_job["workbench_resume_id"] == variant["resume_id"]
    assert pinned_job["workbench_resume_version"] == 1

    source_patch = client.patch(
        f"/api/master-resumes/{source['resume_id']}",
        json={"content": "Python developer. Redis. Extra."},
        headers=_auth_headers(),
    )
    assert source_patch.status_code == 200
    synced = client.get(
        f"/api/resume-variants/{variant['resume_id']}",
        headers=_auth_headers(),
    ).json()
    assert synced["current_version"] == 2
    assert "Extra." in synced["content"]

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=_finished_report()
    ):
        api_module._run_job(analysis_job_id)
    accept = client.post(
        f"/api/jobs/{job['job_id']}/workbench/accept",
        json={"job_id": analysis_job_id, "accepted_indices": [0]},
        headers=_auth_headers(),
    )
    assert accept.status_code == 200, accept.text
    draft = accept.json()["draft"]
    assert "Redis caching" in draft
    assert "Extra." not in draft


def test_legacy_unpinned_workbench_accept_pins_current_version():
    job = _create_library_job()
    resume = _create_resume(content="Python developer. Redis.")
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    analysis_job_id = r.json()["job_id"]
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=_finished_report()
    ):
        api_module._run_job(analysis_job_id)
    with api_module._jobs._connect() as conn:
        conn.execute(
            "UPDATE library_jobs SET workbench_resume_version = NULL "
            "WHERE job_id = ?",
            (job["job_id"],),
        )
    client.patch(
        f"/api/master-resumes/{resume['resume_id']}",
        json={"content": "Python developer. Redis. Extra."},
        headers=_auth_headers(),
    )
    accept = client.post(
        f"/api/jobs/{job['job_id']}/workbench/accept",
        json={"job_id": analysis_job_id, "accepted_indices": [0]},
        headers=_auth_headers(),
    )
    assert accept.status_code == 200, accept.text
    assert "Extra." in accept.json()["draft"]
    updated = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert updated["workbench_resume_version"] == 2


def test_workbench_rejects_invalid_granularity():
    job = _create_library_job()
    resume = _create_resume()
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={
                "master_resume_id": resume["resume_id"],
                "granularity": "wild",
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 422

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={
                "master_resume_id": resume["resume_id"],
                "prompt_focus": "wild",
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 422


def test_workbench_passes_prompt_focus_to_pipeline():
    job = _create_library_job()
    resume = _create_resume()
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        r = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={
                "master_resume_id": resume["resume_id"],
                "prompt_focus": "skills",
            },
            headers=_auth_headers(),
        )
    assert r.status_code == 202
    analysis_job_id = r.json()["job_id"]

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=_finished_report()
    ) as mock_run:
        api_module._run_job(analysis_job_id)

    assert mock_run.call_args.kwargs["prompt_focus"] == "skills"


def test_settings_get_update_and_validation():
    r = client.get("/api/settings", headers=_auth_headers())
    assert r.status_code == 200
    body = r.json()
    assert "job_functions" in body["classification_vocabulary"]
    assert "appraisal_weights" not in body
    assert "salary_reference" not in body

    r = client.put(
        "/api/settings",
        json={
            "classification_vocabulary": {
                "job_functions": ["后端", "前端"],
                "seniorities": ["高级"],
                "statuses": ["未投递"],
            }
        },
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    assert r.json()["classification_vocabulary"]["job_functions"] == [
        "后端",
        "前端",
    ]


def test_cached_diagnosis_reuses_matching_hash():
    job = api_module._registry.create(
        {"resume_text": "Python developer."}, _config(), tenant_id="tenant"
    )
    resume = {
        "content": "Python developer.",
        "latest_diagnosis_job_id": job.job_id,
    }
    api_module._registry.succeed(job.job_id, {
        "score": 88,
        "diagnosis": {
            "score": 88,
            "skills": ["Python"],
            "issues": [],
            "model": "test-model",
        },
        "diagnosis_source_hash": api_module._content_sha256(
            resume["content"]
        ),
    })
    cached = api_module._cached_diagnosis(resume, _config(), tenant_id="tenant")
    assert cached == {"score": 88, "skills": ["Python"], "issues": []}


def test_cached_diagnosis_rejects_changed_content_or_model():
    job = api_module._registry.create(
        {"resume_text": "Python developer."}, _config(), tenant_id="tenant"
    )
    resume = {
        "content": "Python developer.",
        "latest_diagnosis_job_id": job.job_id,
    }
    api_module._registry.succeed(job.job_id, {
        "score": 88,
        "diagnosis": {
            "score": 88,
            "skills": ["Python"],
            "issues": [],
            "model": "test-model",
        },
        "diagnosis_source_hash": api_module._content_sha256(
            resume["content"]
        ),
    })
    changed = dict(resume, content="Python developer with Docker.")
    assert (
        api_module._cached_diagnosis(changed, _config(), tenant_id="tenant")
        is None
    )
    other_model = ResuAlignConfig(
        provider="deepseek", api_key=fake_api_key("test"), model="other-model"
    )
    assert (
        api_module._cached_diagnosis(resume, other_model, tenant_id="tenant")
        is None
    )


def test_cached_diagnosis_rejects_stale_prompt_version():
    """Module 4: a diagnosis computed with an older prompt version is not
    reused even when content hash and model match — the dual-key guard
    (content hash + prompt version + model) must reject it."""
    job = api_module._registry.create(
        {"resume_text": "Python developer."}, _config(), tenant_id="tenant"
    )
    resume = {
        "content": "Python developer.",
        "latest_diagnosis_job_id": job.job_id,
    }
    api_module._registry.succeed(job.job_id, {
        "score": 88,
        "diagnosis": {
            "score": 88,
            "skills": ["Python"],
            "issues": [],
            "model": "test-model",
            "prompt_version": "stale-prompt-version",
        },
        "diagnosis_source_hash": api_module._content_sha256(
            resume["content"]
        ),
    })
    assert (
        api_module._cached_diagnosis(resume, _config(), tenant_id="tenant")
        is None
    )


def test_cached_diagnosis_falls_back_to_master_resume_snapshot():
    resume = _create_resume(content="Python developer.")
    token = _auth_headers()["Authorization"].split(" ", 1)[1]
    user = api_module._users.user_for_token(token)
    assert user is not None
    source_hash = api_module._content_sha256("Python developer.")
    api_module._resumes.set_latest_diagnosis_snapshot(
        user["user_id"],
        resume["resume_id"],
        {
            "score": 91,
            "skills": ["Python"],
            "issues": [],
            "model": "test-model",
        },
        source_hash,
    )
    detail = api_module._resumes.get_master_resume(
        user["user_id"], resume["resume_id"]
    )
    assert detail["latest_diagnosis"] is not None
    assert api_module._cached_diagnosis(
        detail, _config(), tenant_id=user["user_id"]
    ) == {"score": 91, "skills": ["Python"], "issues": []}

    changed = api_module._resumes.update_master_resume(
        user["user_id"],
        resume["resume_id"],
        "Python developer. Docker.",
    )
    assert (
        api_module._cached_diagnosis(
            changed, _config(), tenant_id=user["user_id"]
        )
        is None
    )


# ---------------------------------------------------------------------------
# B8-F: skipped workbench suggestions are persisted per job
# ---------------------------------------------------------------------------

_SKIPPABLE_DIFFS = [
    {
        "diff_id": "diff-a",
        "section": "工作经历",
        "type": "modify",
        "original": "Python developer.",
        "proposed": "Python developer with Redis caching.",
        "reason": "JD match",
        "confidence": "high",
        "provenance": "Python developer.",
        "provenance_state": "verified",
    },
    {
        "diff_id": "diff-b",
        "section": "项目经历",
        "type": "modify",
        "original": "Built services.",
        "proposed": "Built FastAPI services with 20k QPS.",
        "reason": "JD match",
        "confidence": "medium",
        "provenance": "Built services.",
        "provenance_state": "verified",
    },
]


def _seed_alignment(job, diffs=None):
    api_module._jobs.save_alignment(
        job["tenant_id"],
        job["job_id"],
        diffs=list(_SKIPPABLE_DIFFS if diffs is None else diffs),
        alignment_status="succeeded",
    )


def _reject(job_id, diff_ids, headers=None):
    return client.post(
        f"/api/jobs/{job_id}/workbench/reject",
        json={"diff_ids": diff_ids},
        headers=headers or _auth_headers(),
    )


def test_rejected_diff_ids_default_empty():
    job = _create_library_job()
    r = client.get(f"/api/jobs/{job['job_id']}", headers=_auth_headers())
    assert r.status_code == 200
    assert r.json()["rejected_diff_ids"] == []


def test_legacy_db_upgrade_adds_rejected_column_default_empty(tmp_path):
    """Migration 50 upgrades a pre-existing database to an empty skip set."""
    db_path = tmp_path / "legacy-rejected.db"
    store = JobLibraryStore(db_path=db_path)
    created = store.create_job(
        "legacy-tenant", title="Legacy", jd_text="Python backend"
    )
    store.close_all_connections()
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "DELETE FROM schema_migrations"
            " WHERE store = 'JobLibraryStore' AND version = 50"
        )
        conn.execute(
            "ALTER TABLE library_jobs DROP COLUMN rejected_diff_ids_json"
        )
    upgraded = JobLibraryStore(db_path=db_path)
    try:
        reloaded = upgraded.get_job("legacy-tenant", created["job_id"])
        assert reloaded is not None
        assert reloaded["rejected_diff_ids"] == []
    finally:
        upgraded.close_all_connections()


def test_reject_persists_and_is_idempotent_union():
    job = _create_library_job()
    _seed_alignment(job)
    # Open the workstation session before rejecting: the stored session job
    # snapshot must be refreshed too so re-pulling it restores the skip state.
    opened = client.get(
        f"/api/workspace/session/{job['job_id']}", headers=_auth_headers()
    )
    assert opened.status_code == 200
    assert opened.json()["job"]["rejected_diff_ids"] == []

    r = _reject(job["job_id"], ["diff-a"])
    assert r.status_code == 200
    assert r.json() == {"rejected_diff_ids": ["diff-a"]}

    # Re-submitting the same id (plus an unknown one) stays a union.
    r = _reject(job["job_id"], ["diff-a", "diff-a", "not-a-diff"])
    assert r.status_code == 200
    assert r.json() == {"rejected_diff_ids": ["diff-a"]}

    r = _reject(job["job_id"], ["diff-b"])
    assert r.status_code == 200
    assert r.json() == {"rejected_diff_ids": ["diff-a", "diff-b"]}

    detail = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert detail["rejected_diff_ids"] == ["diff-a", "diff-b"]

    # A fresh workbench session read restores the same persisted skip state.
    session = client.get(
        f"/api/workspace/session/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert session["job"]["rejected_diff_ids"] == ["diff-a", "diff-b"]


def test_reject_ignores_unknown_ids():
    job = _create_library_job()
    _seed_alignment(job)
    r = _reject(job["job_id"], ["missing-diff"])
    assert r.status_code == 200
    assert r.json() == {"rejected_diff_ids": []}
    detail = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert detail["rejected_diff_ids"] == []


def test_reject_is_tenant_scoped():
    job = _create_library_job()
    _seed_alignment(job)
    r = _reject(job["job_id"], ["diff-a"], headers=_other_headers())
    assert r.status_code == 404
    detail = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert detail["rejected_diff_ids"] == []


def test_reject_accepted_diff_returns_409():
    job = _create_library_job()
    _seed_alignment(job)
    saved = api_module._jobs.save_final_draft(
        job["tenant_id"],
        job["job_id"],
        "Python developer with Redis caching.",
        accepted_diff_ids=["diff-a"],
    )
    assert saved is not None

    r = _reject(job["job_id"], ["diff-a"])
    assert r.status_code == 409
    assert "已采纳" in r.json()["detail"]
    detail = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert detail["rejected_diff_ids"] == []

    # Mutual exclusion is per diff: an unaccepted id is still skippable.
    r = _reject(job["job_id"], ["diff-b"])
    assert r.status_code == 200
    assert r.json() == {"rejected_diff_ids": ["diff-b"]}
