"""T4: alignment persistence, kanban bulk status, and crawl task state."""

from __future__ import annotations

import json
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.job_library import JobLibraryStore
from resualign.jobs import JobRegistry
from resualign.models import (
    DiffItem,
    EvalScore,
    GapReport,
    JDProfile,
    Report,
    ResuAlignConfig,
    TailoredResume,
)
from resualign.settings_store import SettingsStore
from resualign.workspace import (
    ApplicationStore,
    MasterResumeStore,
    UserStore,
)
from tests.conftest import fake_api_key, fake_password

client = TestClient(app)
_auth_cache = None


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
            "_session_store",
            "_PERSONAL_MODE",
            "_payloads",
        )
    }
    db_path = tmp_path / "alignment.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
    api_module._session_store = api_module._workbench_service.WorkstationSessionStore()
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
        json={"email": "alignment@example.com", "password": fake_password("123")},
    )
    token = client.post(
        "/api/auth/login",
        json={"email": "alignment@example.com", "password": fake_password("123")},
    ).json()["token"]
    _auth_cache = {"Authorization": f"Bearer {token}"}
    return _auth_cache


def _create_job() -> dict:
    with patch("resualign.api._classify_job", return_value={}):
        return client.post(
            "/api/jobs",
            json={
                "title": "Backend Engineer",
                "jd_text": (
                    "Python backend engineer with Redis "
                    f"{time.time_ns()}."
                ),
            },
            headers=_auth_headers(),
        ).json()


def _create_resume() -> dict:
    return client.post(
        "/api/master-resumes",
        json={
            "title": "Master Resume",
            "content": "Python developer with FastAPI.",
        },
        headers=_auth_headers(),
    ).json()


def test_save_alignment_round_trip(tmp_path):
    store = JobLibraryStore(db_path=tmp_path / "store.db")
    job = store.create_job(
        tenant_id="tenant-1",
        title="Backend",
        jd_text="Python backend engineer.",
    )
    saved = store.save_alignment(
        "tenant-1",
        job["job_id"],
        jd_profile={
            "must_have_skills": ["Python"],
            "business_scenarios": ["high concurrency"],
        },
        gap_report={"missing_keywords": ["Redis"], "strength_matches": ["Python"]},
        match_score=88.0,
        diffs=[
            {
                "type": "modify",
                "original": "Python developer.",
                "proposed": "Python developer with Redis caching.",
            }
        ],
        invalid_diffs=[{"type": "add", "original": "", "proposed": "Fake skill."}],
        draft="# Experience\nPython developer with Redis caching.",
        eval_score={"jd_match_score": 88, "gap_coverage": 0.8},
        model="test-model",
        prompt_version="engine.v1",
    )
    assert saved is not None
    assert saved["alignment_status"] == "succeeded"
    assert saved["match_score"] == 88.0
    assert saved["jd_profile"]["must_have_skills"] == ["Python"]
    assert saved["gap_report"]["missing_keywords"] == ["Redis"]
    assert saved["diffs"][0]["proposed"].endswith("Redis caching.")
    assert saved["invalid_diffs"][0]["proposed"] == "Fake skill."
    assert saved["draft"].startswith("# Experience")
    assert saved["eval_score"]["jd_match_score"] == 88
    assert saved["analysis_ready"] is True

    again = store.get_job("tenant-1", job["job_id"])
    assert again["jd_profile"]["business_scenarios"] == ["high concurrency"]
    assert again["prompt_version"] == "engine.v1"
    assert again["model"] == "test-model"
    assert again["generated_at"] is not None


def test_bulk_update_status_single_transaction_optimistic_lock(tmp_path):
    store = JobLibraryStore(db_path=tmp_path / "store.db")
    first = store.create_job(
        tenant_id="tenant-1", title="A", jd_text="Python A."
    )
    second = store.create_job(
        tenant_id="tenant-1", title="B", jd_text="Python B."
    )
    store.update_job("tenant-1", second["job_id"], status="applied")

    results = store.bulk_update_status(
        "tenant-1",
        [first["job_id"], second["job_id"], "missing-id"],
        "interview",
        expected_status="draft",
    )
    by_id = {item["job_id"]: item for item in results}
    assert by_id[first["job_id"]]["status"] == "updated"
    assert by_id[first["job_id"]]["updated"] is True
    assert by_id[second["job_id"]]["status"] == "conflict"
    assert by_id[second["job_id"]]["updated"] is False
    assert by_id["missing-id"]["status"] == "not_found"

    assert store.get_job("tenant-1", first["job_id"])["status"] == "interview"
    assert store.get_job("tenant-1", second["job_id"])["status"] == "applied"


def test_kanban_bulk_status_api_idempotent():
    job_one = _create_job()
    job_two = _create_job()
    payload = {
        "job_ids": [job_one["job_id"], job_two["job_id"]],
        "status": "applied",
        "idempotency_key": "bulk-key-1",
    }
    first = client.post(
        "/api/kanban/bulk-status", json=payload, headers=_auth_headers()
    )
    assert first.status_code == 200
    body = first.json()
    assert body["updated"] == 2
    assert body["total"] == 2
    assert all(item["status"] == "updated" for item in body["results"])

    replay = client.post(
        "/api/kanban/bulk-status", json=payload, headers=_auth_headers()
    )
    assert replay.status_code == 200
    assert replay.json() == body
    # Replaying does not double-apply or alter the stored status.
    assert (
        client.get(
            f"/api/jobs/{job_one['job_id']}", headers=_auth_headers()
        ).json()["status"]
        == "applied"
    )


def test_kanban_bulk_status_limits_and_validates():
    too_many = client.post(
        "/api/kanban/bulk-status",
        json={"job_ids": [f"job-{i}" for i in range(201)], "status": "draft"},
        headers=_auth_headers(),
    )
    assert too_many.status_code == 422
    empty = client.post(
        "/api/kanban/bulk-status",
        json={"job_ids": [], "status": "draft"},
        headers=_auth_headers(),
    )
    assert empty.status_code == 422
    bad_status = client.post(
        "/api/kanban/bulk-status",
        json={"job_ids": ["job-1"], "status": "not-a-status"},
        headers=_auth_headers(),
    )
    assert bad_status.status_code == 422


def test_workbench_success_persists_alignment():
    job = _create_job()
    resume = _create_resume()
    diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="JD match",
        confidence="high",
        provenance="Python developer.",
    )
    report = Report(
        score=84,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(
            must_have_skills=["Python"],
            nice_to_have_skills=["Redis"],
        ),
        gap_report=GapReport(
            missing_keywords=["Redis"],
            strength_matches=["Python"],
        ),
        tailored_resume=TailoredResume(
            sections={"experience": "Built FastAPI with Redis caching"},
            diffs=[diff],
        ),
        diffs=[diff],
        eval_score=EvalScore(
            jd_match_score=90,
            improvement=6,
            hallucination_detected=False,
            gap_coverage=0.8,
        ),
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    analysis_job_id = queued.json()["job_id"]

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert persisted["alignment_status"] == "succeeded"
    assert persisted["analysis_ready"] is True
    assert persisted["match_score"] == 94.8
    assert persisted["match_score_detail"]["total"] == 94.8
    assert persisted["match_reason"].startswith("基于规则评分：")
    assert persisted["diffs"][0]["proposed"] == (
        "Python developer with Redis caching."
    )
    assert persisted["jd_profile"]["must_have_skills"] == ["Python"]
    assert persisted["gap_report"]["missing_keywords"] == ["Redis"]
    assert persisted["draft"] == "Built FastAPI with Redis caching"
    assert persisted["model"] == "test-model"


def test_workspace_session_hydrates_persisted_results_after_restart():
    """B6: reopening a job renders the persisted alignment, not empty state."""
    job = _create_job()
    resume = _create_resume()
    diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="JD match",
        confidence="high",
        provenance="Python developer.",
    )
    report = Report(
        score=84,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(
            must_have_skills=["Python"],
            nice_to_have_skills=["Redis"],
        ),
        gap_report=GapReport(
            missing_keywords=["Redis"],
            strength_matches=["Python"],
        ),
        tailored_resume=TailoredResume(
            sections={"experience": "Built FastAPI with Redis caching"},
            diffs=[diff],
        ),
        diffs=[diff],
        eval_score=EvalScore(
            jd_match_score=90,
            improvement=6,
            hallucination_detected=False,
            gap_coverage=0.8,
        ),
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        client.get(
            f"/api/workspace/session/{job['job_id']}",
            headers=_auth_headers(),
        )
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    analysis_job_id = queued.json()["job_id"]
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert persisted["analysis_ready"] is True

    # Simulate a restart: no live session exists for this job.
    api_module._session_store = (
        api_module._workbench_service.WorkstationSessionStore()
    )
    r = client.get(
        f"/api/workspace/session/{job['job_id']}",
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    state = r.json()
    assert state["jd"]["profile"]["must_have_skills"] == ["Python"]
    assert state["gap"]["gap_report"]["missing_keywords"] == ["Redis"]
    assert state["gap"]["score"] == 94.8
    assert state["alignment"]["status"] == "succeeded"
    assert state["alignment"]["diffs"][0]["proposed"] == (
        "Python developer with Redis caching."
    )
    assert state["alignment"]["draft"] == "Built FastAPI with Redis caching"


def test_workbench_probe_402_blocks_with_actionable_message():
    """Phase A1: a definitive quota failure (402) blocks queueing with an
    actionable message instead of a 150s timeout then a failed job."""
    job = _create_job()
    resume = _create_resume()
    with patch(
        "resualign.api._probe_active_llm_quick",
        return_value=(False, "模型账户欠费或余额不足，请充值后重试"),
    ), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        resp = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert resp.status_code == 422
    assert "欠费" in resp.json()["detail"]


def test_workbench_probe_network_error_is_non_blocking():
    """Phase A1: network/timeout probe states must NOT block queueing; the
    run proceeds and its failure surfaces via last_alignment_error."""
    job = _create_job()
    resume = _create_resume()
    with patch(
        "resualign.api._probe_active_llm_quick",
        return_value=(True, ""),
    ), patch(
        "resualign.api.build_config", return_value=_config()
    ), patch("resualign.api._queue_job", return_value="job-abc"):
        resp = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert resp.status_code == 202


def test_noop_diffs_filtered_into_invalid():
    """Phase A2: modify diffs whose proposed == original are no-ops; they
    must not count as accepted advice and land in invalid_diffs."""
    job = _create_job()
    resume = _create_resume()
    noop = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer.",
        reason="no measurable outcomes",
        confidence="high",
        provenance="Python developer.",
    )
    real = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="JD match",
        confidence="high",
        provenance="Python developer.",
    )
    report = Report(
        score=84,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=["Redis"]),
        tailored_resume=TailoredResume(
            sections={"experience": "Built FastAPI"},
            diffs=[noop, real],
        ),
        diffs=[noop, real],
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    analysis_job_id = queued.json()["job_id"]
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)
    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert len(persisted["diffs"]) == 1
    assert persisted["diffs"][0]["proposed"] == (
        "Python developer with Redis caching."
    )
    assert len(persisted["invalid_diffs"]) == 1
    assert persisted["invalid_diffs"][0]["original"] == "Python developer."


def test_eval_hallucination_blocks_diffs_into_invalid():
    """P0 #74：evaluator 自评判定幻觉时硬阻断——diffs 整体降级 invalid，
    不作为已验证建议保存（此前只扣 5 分不阻断）。"""
    job = _create_job()
    resume = _create_resume()
    diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="JD match",
        confidence="high",
        provenance="Python developer.",
    )
    report = Report(
        score=84,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=["Redis"]),
        tailored_resume=TailoredResume(
            sections={"experience": "Built FastAPI with Redis caching"},
            diffs=[diff],
        ),
        diffs=[diff],
        eval_score=EvalScore(
            jd_match_score=90,
            improvement=6,
            hallucination_detected=True,
            hallucination_details=["编造了 Redis 经验"],
            gap_coverage=0.8,
        ),
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    analysis_job_id = queued.json()["job_id"]
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)
    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    # #111/ADR-0041 决定 5：本 job 有缺口（missing Redis）且全部拦截
    # usable=0 → 质量失败就该红、可重跑（旧语义「拦截后仍 succeeded」废除）。
    assert persisted["alignment_status"] == "failed"
    assert persisted["usable_diffs"] == 0
    assert persisted["has_gap"] is True
    assert persisted["alignment_reason"] == "model_failed"
    assert persisted["last_alignment_error"].startswith("no_output: ")
    assert persisted["diffs"] == []
    assert len(persisted["invalid_diffs"]) == 1
    blocked = persisted["invalid_diffs"][0]
    assert blocked["provenance_state"] == "fabricated"
    assert "真实性评估" in blocked["reason"]


def test_no_safe_rewrite_persists_explanatory_no_output():
    """#166:等 evidence 锚点为空时，完成态必须可机读且有具体原因。"""
    job = _create_job()
    resume = _create_resume()
    reason = (
        "岗位要求 Kubernetes，但简历原文没有可逐字定位的证据，"
        "因此没有安全改写。"
    )
    report = Report(
        score=72,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Kubernetes"]),
        gap_report=GapReport(missing_keywords=["Kubernetes"]),
        tailored_resume=TailoredResume(
            no_safe_rewrite=True,
            no_safe_rewrite_reason=reason,
        ),
        diffs=[],
        no_safe_rewrite=True,
        no_safe_rewrite_reason=reason,
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        client.get(
            f"/api/workspace/session/{job['job_id']}",
            headers=_auth_headers(),
        )
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    analysis_job_id = queued.json()["job_id"]

    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert persisted["alignment_status"] == "failed"
    assert persisted["usable_diffs"] == 0
    assert persisted["has_gap"] is True
    assert persisted["alignment_reason"] == "no_safe_rewrite"
    assert persisted["last_alignment_error"] == f"no_output: {reason}"
    assert persisted["alignment_error"] == reason

    live_workspace = client.get(
        f"/api/workspace/session/{job['job_id']}",
        headers=_auth_headers(),
    ).json()
    with client.stream(
        "GET",
        f"/api/workbench/session/{live_workspace['session_id']}/events?replay=1",
        headers=_auth_headers(),
    ) as stream:
        current_event = ""
        result_event = None
        for line in stream.iter_lines():
            if line.startswith("event: "):
                current_event = line.split(" ", 1)[1]
            elif line.startswith("data: ") and current_event == "job.result":
                result_event = json.loads(line[6:])
    assert result_event is not None
    assert result_event["alignment"]["status"] == "failed"
    assert result_event["alignment"]["reason"] == "no_safe_rewrite"
    assert result_event["alignment"]["error"] == reason
    assert "no_output:" not in result_event["alignment"]["error"]

    api_module._session_store = (
        api_module._workbench_service.WorkstationSessionStore()
    )
    workspace = client.get(
        f"/api/workspace/session/{job['job_id']}",
        headers=_auth_headers(),
    ).json()
    assert workspace["alignment"]["reason"] == "no_safe_rewrite"
    assert workspace["alignment"]["error"] == reason
    assert workspace["alignment"]["notice"] is None
    assert "no_output:" not in workspace["alignment"]["error"]


def test_tailor_degraded_without_diff_persists_model_failure():
    job = _create_job()
    resume = _create_resume()
    report = Report(
        score=72,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=[]),
        tailored_resume=TailoredResume(),
        diffs=[],
        tailor_degraded=True,
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    analysis_job_id = queued.json()["job_id"]
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)

    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert persisted["alignment_status"] == "failed"
    assert persisted["alignment_reason"] == "model_failed"
    assert persisted["usable_diffs"] == 0
    assert persisted["last_alignment_error"].startswith("no_output: ")
    workspace = client.get(
        f"/api/workspace/session/{job['job_id']}",
        headers=_auth_headers(),
    ).json()
    assert workspace["alignment"]["reason"] == "model_failed"
    assert workspace["alignment"]["error"]
    assert "no_output:" not in workspace["alignment"]["error"]


def _persist_single_diff_job(diff: DiffItem) -> str:
    """Queue + run a workbench job that persists exactly one diff; return
    the library job_id for rewrite-route tests."""
    job = _create_job()
    resume = _create_resume()
    report = Report(
        score=84,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=["Redis"]),
        tailored_resume=TailoredResume(
            sections={"experience": "Built FastAPI"},
            diffs=[diff],
        ),
        diffs=[diff],
    )
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    analysis_job_id = queued.json()["job_id"]
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=report
    ):
        api_module._run_job(analysis_job_id)
    return job["job_id"]


def test_rewrite_route_verified_result_moves_into_diffs():
    """P0 #76：重写产物过内容级校验（verified）才能进入 diffs 队列。"""
    diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with caching.",
        reason="queued for rewrite",
        confidence="low",
        provenance="Python developer.",
        provenance_state="missing",
    )
    job_id = _persist_single_diff_job(diff)
    persisted = client.get(
        f"/api/jobs/{job_id}", headers=_auth_headers()
    ).json()
    diff_id = persisted["diffs"][0]["diff_id"]
    rewritten = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="rewrite ok",
        confidence="high",
        provenance="Python developer.",
        provenance_state="verified",
    )
    with patch(
        "resualign.api.build_config", return_value=_config()
    ), patch("resualign.api.OpenAIClient"), patch(
        "resualign.api.rewrite_bullet", return_value=rewritten
    ):
        response = client.post(
            f"/api/jobs/{job_id}/workbench/rewrite",
            json={"diff_id": diff_id, "instruction": "concise"},
            headers=_auth_headers(),
        )
    assert response.status_code == 200
    assert response.json()["provenance_state"] == "verified"
    updated = client.get(
        f"/api/jobs/{job_id}", headers=_auth_headers()
    ).json()
    assert len(updated["diffs"]) == 1
    assert updated["diffs"][0]["provenance_state"] == "verified"
    assert updated["invalid_diffs"] == []


def test_rewrite_route_fabricated_result_stays_in_invalid():
    """P0 #76：重写产物未过内容级校验时不得自动洗白进 diffs。"""
    diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with caching.",
        reason="queued for rewrite",
        confidence="low",
        provenance="Python developer.",
        provenance_state="missing",
    )
    job_id = _persist_single_diff_job(diff)
    persisted = client.get(
        f"/api/jobs/{job_id}", headers=_auth_headers()
    ).json()
    diff_id = persisted["diffs"][0]["diff_id"]
    rewritten = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Led a 20-person team at Stanford.",
        reason="已拦截：数字 20 在简历原文中无依据",
        confidence="high",
        provenance="Python developer.",
        provenance_state="fabricated",
    )
    with patch(
        "resualign.api.build_config", return_value=_config()
    ), patch("resualign.api.OpenAIClient"), patch(
        "resualign.api.rewrite_bullet", return_value=rewritten
    ):
        response = client.post(
            f"/api/jobs/{job_id}/workbench/rewrite",
            json={"diff_id": diff_id, "instruction": "quantified"},
            headers=_auth_headers(),
        )
    assert response.status_code == 200
    assert response.json()["provenance_state"] == "fabricated"
    updated = client.get(
        f"/api/jobs/{job_id}", headers=_auth_headers()
    ).json()
    assert updated["diffs"] == []
    assert len(updated["invalid_diffs"]) == 1
    assert updated["invalid_diffs"][0]["provenance_state"] == "fabricated"


def test_save_alignment_hint_field_roundtrip(tmp_path):
    """tailor 降级时 last_alignment_error 作为 succeeded 运行的提示字段
    持久化；正常成功用 None 清掉旧提示。"""
    store = JobLibraryStore(db_path=tmp_path / "jobs.db")
    job_id = store.create_job("t1", title="提示字段", jd_text="JD")["job_id"]
    store.update_job("t1", job_id, alignment_status="queued")

    store.save_alignment(
        "t1", job_id, alignment_status="succeeded",
        last_alignment_error="改写阶段多次失败，本轮只产出诊断与缺口分析",
    )
    degraded = store.get_job("t1", job_id)
    assert degraded["alignment_status"] == "succeeded"
    assert "改写阶段多次失败" in (degraded["last_alignment_error"] or "")

    store.save_alignment("t1", job_id, alignment_status="succeeded")
    retried = store.get_job("t1", job_id)
    assert retried["last_alignment_error"] is None


def test_alignment_metrics_run_and_adoption(tmp_path):
    """度量表：run 计数、定稿埋点（saves + 采纳分子分母）、窗口聚合与
    零分母语义（adoption_ratio=None 而非伪装 100%）。"""
    store = JobLibraryStore(db_path=tmp_path / "jobs.db")
    job_id = store.create_job("t1", title="度量", jd_text="JD")["job_id"]

    store.record_alignment_run("t1")
    store.record_alignment_run("t1")
    store.update_job("t1", job_id, alignment_status="queued")
    store.save_alignment("t1", job_id, alignment_status="succeeded")
    # 定稿：8 条 diffs 采纳 3 条（provenance_state 由 accepted_diff_ids 驱动）
    diffs = [
        {
            "diff_id": f"d{i}",
            "type": "modify",
            "original": "x",
            "provenance_state": "verified",
        }
        for i in range(8)
    ]
    store.save_alignment("t1", job_id, diffs=diffs, alignment_status="succeeded")
    store.save_final_draft(
        "t1", job_id, "定稿内容", accepted_diff_ids=["d0", "d3", "d7"]
    )

    summary = store.alignment_quality_summary("t1")
    assert summary["runs"] == 2
    assert summary["saves"] == 1
    assert summary["diffs_total"] == 8
    assert summary["diffs_accepted"] == 3
    assert summary["adoption_ratio"] == 0.375

    empty = store.alignment_quality_summary("no-such-tenant")
    assert empty["saves"] == 0
    assert empty["adoption_ratio"] is None


def test_stale_run_cannot_overwrite_newer_workbench_product():
    """B12-RA：停等后重跑（竞态下绕过 409）时，旧运行完成不得覆盖新一轮
    产物，也不得向打开着的工作台推旧结果；注册任务本身仍算 succeeded。"""
    job = _create_job()
    resume = _create_resume()
    live = client.get(
        f"/api/workspace/session/{job['job_id']}", headers=_auth_headers()
    ).json()

    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    stale_job_id = queued.json()["job_id"]

    token = _auth_headers()["Authorization"].split(" ", 1)[1]
    user = api_module._users.user_for_token(token)
    newer_payload = {
        "resume_text": "Python developer with FastAPI.",
        "jd_text": job["jd_text"],
        "jd_url": None,
        "run_eval": False,
        "granularity": "medium",
        "prompt_focus": "balanced",
        "custom_prompt": "",
        "master_resume_id": resume["resume_id"],
        "library_job_id": job["job_id"],
    }
    # 直接造出更新的运行 B 并把岗位钉到 B：模拟 409 检查与 _queue_job 之间
    # 的竞态窗口，而不是走 HTTP 路径。
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        newer_job_id = api_module._queue_job(
            user, newer_payload, workbench=True
        )
    api_module._jobs.update_job(
        user["user_id"], job["job_id"], workbench_job_id=newer_job_id
    )

    stale_diff = DiffItem(
        type="modify",
        original="Python developer.",
        proposed="Python developer with Redis caching.",
        reason="stale run",
        confidence="high",
        provenance="Python developer.",
    )
    stale_report = Report(
        score=70,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=["Redis"]),
        tailored_resume=TailoredResume(
            sections={"experience": "A draft"},
            diffs=[stale_diff],
        ),
        diffs=[stale_diff],
    )
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=stale_report
    ):
        api_module._run_job(stale_job_id)

    persisted = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    assert persisted["draft"] != "A draft"
    assert persisted["draft"] is None
    assert persisted["diffs"] == []
    assert api_module._registry.get(stale_job_id).status == "succeeded"

    session = api_module._session_store.get(live["session_id"])
    assert session is not None
    result_events = [
        item for item in session["events"] if item["event"] == "job.result"
    ]
    assert result_events == []


def test_application_result_roundtrip_and_validation(tmp_path):
    """归因：合法枚举写入并透出、非法值 422、空串清除（clear-on-empty）。"""
    from resualign.job_library import APPLICATION_RESULTS, UserStoreError

    assert set(APPLICATION_RESULTS) == {
        "screen_pass",
        "ats_reject",
        "no_response",
        "other",
    }
    store = JobLibraryStore(db_path=tmp_path / "jobs.db")
    job_id = store.create_job("t1", title="归因", jd_text="JD")["job_id"]

    updated = store.update_job("t1", job_id, application_result="screen_pass")
    assert updated["application_result"] == "screen_pass"
    row = store.get_job("t1", job_id)
    assert row["application_result"] == "screen_pass"

    with pytest.raises(UserStoreError):
        store.update_job("t1", job_id, application_result="hired_ceo")

    store.update_job("t1", job_id, application_result="")
    assert store.get_job("t1", job_id)["application_result"] is None
    # None 不变更
    store.update_job("t1", job_id, application_result="ats_reject")
    store.update_job("t1", job_id, application_result=None)
    assert store.get_job("t1", job_id)["application_result"] == "ats_reject"
