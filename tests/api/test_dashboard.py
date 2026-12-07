"""Tests for the dashboard aggregation API (GET /api/dashboard)."""

from __future__ import annotations

import sqlite3
import time

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.jobs import JobRegistry
from resualign.settings_store import SettingsStore
from resualign.workspace import (
    ApplicationStore,
    JobLibraryStore,
    MasterResumeStore,
    UserStore,
)
from tests.conftest import fake_password

client = TestClient(app)
_auth_cache = None


@pytest.fixture(autouse=True)
def temp_api_state(tmp_path):
    """Isolate the dashboard tests on a throwaway database."""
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
            "_PERSONAL_MODE",
            "_payloads",
            "_import_batches",
        )
    }
    db_path = tmp_path / "dashboard.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
    api_module._PERSONAL_MODE = False
    api_module._payloads = {}
    api_module._import_batches = {}
    _auth_cache = None
    yield
    for name, value in saved.items():
        setattr(api_module, name, value)
    _auth_cache = None


def _auth_headers() -> dict[str, str]:
    global _auth_cache
    if _auth_cache is not None:
        return _auth_cache
    assert (
        client.post(
            "/api/auth/signup",
            json={"email": "dashboard@example.com", "password": fake_password("123")},
        ).status_code
        == 201
    )
    token = client.post(
        "/api/auth/login",
        json={"email": "dashboard@example.com", "password": fake_password("123")},
    ).json()["token"]
    _auth_cache = {"Authorization": f"Bearer {token}"}
    return _auth_cache


def _tenant_id() -> str:
    """Return the signed-up user's id (the store tenant scoping key)."""
    return client.get(
        "/api/auth/me", headers=_auth_headers()
    ).json()["user_id"]


def _create_job(tenant_id: str, **overrides) -> dict:
    """Create a library job directly through the store (no LLM involved)."""
    payload: dict = {
        "title": "Backend",
        "jd_text": "Python backend engineer.",
    }
    payload.update(overrides)
    return api_module._jobs.create_job(tenant_id=tenant_id, **payload)


def _set_updated_at(job_id: str, timestamp: float) -> None:
    """Pin a job's updated_at so quick_continue selection is deterministic."""
    conn = sqlite3.connect(str(api_module._jobs.db_path))
    try:
        conn.execute(
            "UPDATE library_jobs SET updated_at = ? WHERE job_id = ?",
            (timestamp, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_dashboard_requires_auth():
    r = client.get("/api/dashboard")
    assert r.status_code == 401


def test_dashboard_empty_state():
    headers = _auth_headers()
    r = client.get("/api/dashboard", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["kpi"] == {
        "resumes": 0,
        "jobs": 0,
        "applied": 0,
        "interview": 0,
        "offer": 0,
        "declined": 0,
        "aligned": 0,
        "no_gap": 0,
    }
    assert body["skill_gaps"] == []
    assert body["quick_continue"] is None


def test_dashboard_aligned_counts_whole_library_beyond_first_page():
    """B7-F：完成率分子是全库口径，不能被 /api/jobs?limit=500 截断。

    构造 505 个岗位，只让最旧的一条（按 updated_at DESC 排在 500 条之外）
    产出可用建议。旧前端按已载入的前 500 条重算会得到 0；接口必须报 1，
    分母仍是全库的 505。
    """
    tenant = _tenant_id()
    aligned = _create_job(
        tenant, title="Aligned beyond page", jd_text="Aligned role text."
    )
    api_module._jobs.save_alignment(
        tenant,
        aligned["job_id"],
        diffs=[{
            "diff_id": "d0",
            "type": "modify",
            "original": "x",
            "proposed": "y",
            "provenance_state": "verified",
        }],
        alignment_status="succeeded",
        usable_diffs=1,
    )
    for index in range(504):
        _create_job(
            tenant,
            title=f"Idle {index}",
            jd_text=f"Idle role text {index}.",
        )
    # 最旧 → ORDER BY updated_at DESC 的最后一条，落在第一页 500 条之外。
    _set_updated_at(aligned["job_id"], time.time() - 100000.0)

    page = client.get("/api/jobs?limit=500", headers=_auth_headers())
    assert page.status_code == 200
    page_jobs = page.json()
    assert len(page_jobs) == 500
    assert aligned["job_id"] not in {job["job_id"] for job in page_jobs}

    kpi = client.get("/api/dashboard", headers=_auth_headers()).json()["kpi"]
    assert kpi["jobs"] == 505
    assert kpi.get("aligned") == 1, "aligned must be counted library-wide"
    assert kpi.get("no_gap") == 0
    assert kpi["aligned"] + kpi["no_gap"] <= kpi["jobs"]


def test_dashboard_alignment_kpi_splits_usable_diffs_and_no_gap():
    """succeeded 按 usable_diffs 分型：>=1 记 aligned，==0 记 no_gap；
    未成功终态（failed/idle）两边都不计。"""
    tenant = _tenant_id()
    usable = _create_job(tenant, title="Usable", jd_text="Usable role text.")
    api_module._jobs.save_alignment(
        tenant,
        usable["job_id"],
        diffs=[
            {"diff_id": "d0", "type": "modify", "original": "x",
             "proposed": "y", "provenance_state": "verified"},
            {"diff_id": "d1", "type": "add", "original": "",
             "proposed": "z", "provenance_state": "verified"},
        ],
        alignment_status="succeeded",
        usable_diffs=2,
    )
    no_gap = _create_job(tenant, title="No gap", jd_text="No gap role text.")
    api_module._jobs.save_alignment(
        tenant,
        no_gap["job_id"],
        diffs=[],
        alignment_status="succeeded",
        usable_diffs=0,
    )
    failed = _create_job(tenant, title="Failed", jd_text="Failed role text.")
    api_module._jobs.save_alignment(
        tenant,
        failed["job_id"],
        diffs=[],
        alignment_status="failed",
        usable_diffs=0,
    )
    _create_job(tenant, title="Idle", jd_text="Idle role text.")

    kpi = client.get("/api/dashboard", headers=_auth_headers()).json()["kpi"]
    assert kpi["jobs"] == 4
    assert kpi.get("aligned") == 1
    assert kpi.get("no_gap") == 1
    assert kpi["aligned"] + kpi["no_gap"] <= kpi["jobs"]


def test_dashboard_kpi_counts_and_followups():
    tenant = _tenant_id()
    api_module._resumes.create_master_resume(
        tenant, "Master", "# Experience\nPython backend engineer."
    )
    _create_job(tenant, title="Draft", jd_text="Draft role text.")
    _create_job(
        tenant,
        title="Applied",
        jd_text="Applied role text.",
        status="已投递",
        applied_at="2026-08-01",
        next_step_due_at="2999-12-31T09:00:00Z",
    )
    _create_job(
        tenant,
        title="Interview",
        jd_text="Interview role text.",
        status="面试中",
        applied_at="2026-08-02",
        next_step_due_at="2999-12-31T09:00:00Z",
    )
    _create_job(
        tenant,
        title="Offer",
        jd_text="Offer role text.",
        status="已拿Offer",
        applied_at="2026-08-03",
        offer_at="2026-08-10",
    )
    _create_job(
        tenant,
        title="Withdrawn",
        jd_text="Withdrawn role text.",
        status="放弃",
        applied_at="2026-08-04",
        next_step_due_at="2000-01-01T00:00:00Z",
    )

    r = client.get("/api/dashboard", headers=_auth_headers())
    assert r.status_code == 200
    kpi = r.json()["kpi"]
    assert kpi["resumes"] == 1
    assert kpi["jobs"] == 5
    # applied系 = current applied/interview/offer + withdrawn with applied_at
    assert kpi["applied"] == 4
    assert kpi["interview"] == 2
    assert kpi["offer"] == 1
    assert kpi["declined"] == 1


def test_dashboard_kpi_uses_historical_peak_for_withdrawn_jobs():
    tenant = _tenant_id()
    _create_job(
        tenant,
        title="Withdrawn Applied",
        jd_text="Withdrawn applied text.",
        status="放弃",
        applied_at="2026-08-01",
    )
    _create_job(
        tenant,
        title="Withdrawn Offer",
        jd_text="Withdrawn offer text.",
        status="放弃",
        applied_at="2026-08-02",
        offer_at="2026-08-10",
    )

    kpi = client.get(
        "/api/dashboard", headers=_auth_headers()
    ).json()["kpi"]
    assert kpi["applied"] == 2
    assert kpi["interview"] == 1
    assert kpi["offer"] == 1
    assert kpi["declined"] == 2


def test_dashboard_rejected_is_not_counted_as_declined():
    """B6-RA: 拒信 is not 放弃; it still proves an application happened."""
    tenant = _tenant_id()
    _create_job(
        tenant,
        title="Rejected",
        jd_text="Rejected role text.",
        status="拒信",
        applied_at="2026-08-01",
    )

    kpi = client.get(
        "/api/dashboard", headers=_auth_headers()
    ).json()["kpi"]
    assert kpi["jobs"] == 1
    assert kpi["applied"] == 1
    assert kpi["declined"] == 0


def test_dashboard_skill_gaps_frequency_and_order():
    tenant = _tenant_id()
    _create_job(
        tenant,
        title="A",
        jd_text="JD text A",
        jd_profile={"must_have_skills": ["Python", "FastAPI"]},
    )
    _create_job(
        tenant,
        title="B",
        jd_text="JD text B",
        jd_profile={"must_have_skills": ["Python", "Redis"]},
    )
    _create_job(
        tenant,
        title="C",
        jd_text="JD text C",
        jd_profile={"must_have_skills": ["FastAPI"]},
    )
    # No JD profile -> contributes nothing.
    _create_job(tenant, title="D", jd_text="JD text D")

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    assert body["skill_gaps"] == [
        {"skill": "FastAPI", "count": 2},
        {"skill": "Python", "count": 2},
        {"skill": "Redis", "count": 1},
    ]


def test_dashboard_skill_gaps_capped_at_eight():
    tenant = _tenant_id()
    skills = [f"Skill{i}" for i in range(10)]
    for i, skill in enumerate(skills):
        _create_job(
            tenant,
            title=f"J{i}",
            jd_text=f"JD text for {skill}.",
            jd_profile={"must_have_skills": [skill]},
        )

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    assert len(body["skill_gaps"]) == 8
    # All counts are 1, so the tie-break orders skills alphabetically.
    assert [item["skill"] for item in body["skill_gaps"]] == sorted(skills[:8])


def test_dashboard_quick_continue_picks_most_recent_unfinished():
    tenant = _tenant_id()
    succeeded = _create_job(
        tenant,
        title="Succeeded",
        jd_text="Succeeded role text.",
        company="Acme",
        alignment_status="succeeded",
    )
    idle = _create_job(
        tenant,
        title="Idle",
        jd_text="Idle role text.",
        company="Beta",
        alignment_status="idle",
    )
    failed = _create_job(
        tenant,
        title="Failed",
        jd_text="Failed role text.",
        alignment_status="failed",
    )
    base = time.time()
    _set_updated_at(succeeded["job_id"], base + 1000.0)
    _set_updated_at(idle["job_id"], base + 500.0)
    _set_updated_at(failed["job_id"], base)

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    quick = body["quick_continue"]
    assert quick["job_id"] == idle["job_id"]
    assert quick["title"] == "Idle"
    assert quick["company"] == "Beta"
    assert quick["alignment_status"] == "idle"
    assert isinstance(quick["updated_at"], (int, float))


def test_dashboard_quick_continue_failed_includes_failure_detail():
    """Module 5: quick_continue carries failure_detail for failed jobs."""
    tenant = _tenant_id()
    failed = _create_job(
        tenant,
        title="Failed",
        jd_text="Failed role text.",
        company="Acme",
        alignment_status="failed",
    )
    api_module._jobs.update_job(
        tenant, failed["job_id"],
        last_alignment_error="no_output: model returned empty",
    )
    idle = _create_job(
        tenant,
        title="Idle",
        jd_text="Idle role text.",
        company="Beta",
        alignment_status="idle",
    )
    base = time.time()
    _set_updated_at(failed["job_id"], base + 1000.0)
    _set_updated_at(idle["job_id"], base)

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    quick = body["quick_continue"]
    assert quick["job_id"] == failed["job_id"]
    assert quick["alignment_status"] == "failed"
    assert quick["alignment_reason"] == "model_failed"
    assert quick["alignment_error"] == "model returned empty"
    assert quick["failure_detail"] == "model returned empty"
    assert "no_output:" not in quick["failure_detail"]


def test_dashboard_quick_continue_idle_has_no_failure_detail():
    """Module 5: idle jobs have failure_detail=None."""
    tenant = _tenant_id()
    idle = _create_job(
        tenant,
        title="Idle",
        jd_text="Idle role text.",
        alignment_status="idle",
    )

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    quick = body["quick_continue"]
    assert quick["job_id"] == idle["job_id"]
    assert quick["alignment_status"] == "idle"
    assert quick["failure_detail"] is None


def test_dashboard_quick_continue_falls_back_to_latest_when_all_succeeded():
    tenant = _tenant_id()
    older = _create_job(
        tenant,
        title="Older",
        jd_text="Older role text.",
        alignment_status="succeeded",
    )
    newest = _create_job(
        tenant,
        title="Newest",
        jd_text="Newest role text.",
        alignment_status="succeeded",
    )
    base = time.time()
    _set_updated_at(older["job_id"], base)
    _set_updated_at(newest["job_id"], base + 1000.0)

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    assert body["quick_continue"]["job_id"] == newest["job_id"]
    assert body["quick_continue"]["alignment_reason"] == "no_gap"


def test_dashboard_is_tenant_scoped():
    tenant_a = _tenant_id()
    _create_job(
        tenant_a,
        title="A job",
        jd_text="A role text.",
        jd_profile={"must_have_skills": ["Python"]},
    )
    aligned_a = _create_job(
        tenant_a, title="A aligned", jd_text="A aligned role text."
    )
    api_module._jobs.save_alignment(
        tenant_a,
        aligned_a["job_id"],
        diffs=[{
            "diff_id": "d0", "type": "modify", "original": "x",
            "proposed": "y", "provenance_state": "verified",
        }],
        alignment_status="succeeded",
        usable_diffs=1,
    )
    api_module._resumes.create_master_resume(tenant_a, "A resume", "content")

    assert (
        client.post(
            "/api/auth/signup",
            json={"email": "b@example.com", "password": fake_password("123")},
        ).status_code
        == 201
    )
    token_b = client.post(
        "/api/auth/login",
        json={"email": "b@example.com", "password": fake_password("123")},
    ).json()["token"]
    headers_b = {"Authorization": f"Bearer {token_b}"}

    body = client.get("/api/dashboard", headers=headers_b).json()
    assert body["kpi"] == {
        "resumes": 0,
        "jobs": 0,
        "applied": 0,
        "interview": 0,
        "offer": 0,
        "declined": 0,
        "aligned": 0,
        "no_gap": 0,
    }
    assert body["skill_gaps"] == []
    assert body["quick_continue"] is None

    # B7-F：B 的全 0 不能靠 A 的计数被漏算——A 自己看仍是全库口径。
    kpi_a = client.get(
        "/api/dashboard", headers=_auth_headers()
    ).json()["kpi"]
    assert kpi_a["jobs"] == 2
    assert kpi_a["aligned"] == 1


def test_dashboard_quality_summary_in_response():
    """DashboardResponse.quality：窗口采纳率聚合随响应返回，零分母为 None。"""
    tenant = _tenant_id()
    api_module._resumes.create_master_resume(
        tenant, "Master", "# Experience\nPython backend engineer."
    )
    job_id = _create_job(tenant, title="Q", jd_text="Q role text.")["job_id"]
    api_module._jobs.record_alignment_run(tenant)
    diffs = [
        {"diff_id": f"d{i}", "type": "modify", "original": "x",
         "provenance_state": "verified"}
        for i in range(4)
    ]
    api_module._jobs.save_alignment(
        tenant, job_id, diffs=diffs, alignment_status="succeeded"
    )
    api_module._jobs.save_final_draft(
        tenant, job_id, "定稿", accepted_diff_ids=["d0", "d1"]
    )

    r = client.get("/api/dashboard", headers=_auth_headers())
    assert r.status_code == 200
    quality = r.json()["quality"]
    assert quality["runs"] == 1
    assert quality["saves"] == 1
    assert quality["diffs_total"] == 4
    assert quality["diffs_accepted"] == 2
    assert quality["adoption_ratio"] == 0.5


def _seed_pending_draft(tenant: str, title: str, score: float | None) -> dict:
    """Create a job that sits in the 待定稿 lane (succeeded + usable diffs)."""
    job = _create_job(tenant, title=title, jd_text=f"{title} role text.")
    api_module._jobs.save_alignment(
        tenant,
        job["job_id"],
        diffs=[{
            "diff_id": "d0", "type": "modify", "original": "x",
            "proposed": "y", "provenance_state": "verified",
        }],
        alignment_status="succeeded",
        usable_diffs=1,
        match_score=score,
    )
    return job


def test_dashboard_quick_continue_prefers_pending_draft():
    """待定稿是唯一「再走一步就完成」的状态，必须压过更新的未分析岗位。

    这是本轮唯一要修的产品缺陷：它的 alignment_status 是 succeeded，
    旧规则会把它当已完成跳过，17 条已产出建议的岗位永远排不到队首。
    """
    tenant = _tenant_id()
    draft = _seed_pending_draft(tenant, "Draft", 10.0)
    newer_idle = _create_job(
        tenant, title="Newer idle", jd_text="Newer idle role text."
    )
    base = time.time()
    _set_updated_at(draft["job_id"], base)
    _set_updated_at(newer_idle["job_id"], base + 1000.0)

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    quick = body["quick_continue"]
    assert quick["job_id"] == draft["job_id"]
    assert quick["next_action"] == "pending_draft"


def test_dashboard_quick_continue_pending_draft_breaks_tie_on_match_score():
    tenant = _tenant_id()
    low = _seed_pending_draft(tenant, "Low score", 40.0)
    high = _seed_pending_draft(tenant, "High score", 90.0)
    base = time.time()
    # 低分那条更新更晚：match_score 必须先于 updated_at 决定。
    _set_updated_at(low["job_id"], base + 1000.0)
    _set_updated_at(high["job_id"], base)

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    assert body["quick_continue"]["job_id"] == high["job_id"]


def test_dashboard_quick_continue_skips_finalized_jobs():
    """已定稿已经完成，不该再占据「继续」卡。"""
    tenant = _tenant_id()
    finalized = _create_job(
        tenant, title="Finalized", jd_text="Finalized role text."
    )
    api_module._jobs.save_alignment(
        tenant, finalized["job_id"],
        diffs=[{"diff_id": "d0", "type": "modify", "original": "x",
                "proposed": "y", "provenance_state": "verified"}],
        alignment_status="succeeded", usable_diffs=1,
    )
    api_module._jobs.save_final_draft(
        tenant, finalized["job_id"], "定稿", accepted_diff_ids=["d0"]
    )
    pending = _seed_pending_draft(tenant, "Still pending", 1.0)
    base = time.time()
    _set_updated_at(finalized["job_id"], base + 1000.0)
    _set_updated_at(pending["job_id"], base)

    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    assert body["quick_continue"]["job_id"] == pending["job_id"]


def test_dashboard_advance_counts_are_library_wide():
    tenant = _tenant_id()
    _seed_pending_draft(tenant, "Draft", 10.0)
    _create_job(tenant, title="Idle", jd_text="Idle role text.")
    body = client.get("/api/dashboard", headers=_auth_headers()).json()
    advance = body["advance"]
    assert advance["pending_draft"] == 1
    assert advance["unanalyzed"] == 1
    total = sum(
        advance[key] for key in
        ("pending_draft", "unanalyzed", "unaligned", "failed", "finalized")
    ) + advance["unclassified"]
    assert total == body["kpi"]["jobs"]
