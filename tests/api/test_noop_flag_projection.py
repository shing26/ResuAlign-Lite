"""显式 no-op 标记投影契约（resualign-noop-flag-20261203）。

AC1–AC3：四条读取路径（job 详情 / workbench 会话 / workspace 会话恢复 /
SSE ``job.result``）都要为每个 diff 下发布尔 ``is_noop``，值与
``is_noop_diff`` 严格一致；历史数据（库内 JSON 无该键）由投影现算，
不写库。
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.api.services.alignment_rules import (
    annotate_noop_flags,
    is_noop_diff,
)
from resualign.job_library import JobLibraryStore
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
    MasterResumeStore,
    UserStore,
)
from tests.conftest import fake_api_key, fake_password

client = TestClient(app)
_auth_cache = None

# 三类边界字符（契约 5.6）：BOM 不是 Python str.strip() 的空白，判 false；
# U+001C / U+0085 是空白，strip 后与原文相同，判 true。
BOM = "﻿"
U001C = "\x1c"
U0085 = "\x85"

REAL_ORIGINAL = "Python developer."
BOM_ORIGINAL = "BOM line."
CONTROL_ORIGINAL = "Control line."
NEL_ORIGINAL = "Next line."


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
    db_path = tmp_path / "noop-flag.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = ApplicationStore(db_path=db_path)
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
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
    if _auth_cache is None:
        client.post(
            "/api/auth/signup",
            json={"email": "noop-flag@test.com", "password": fake_password("123")},
        )
        token = client.post(
            "/api/auth/login",
            json={"email": "noop-flag@test.com", "password": fake_password("123")},
        ).json()["token"]
        _auth_cache = {"Authorization": f"Bearer {token}"}
    return _auth_cache


def _create_job() -> dict:
    with patch("resualign.api._classify_job", return_value={}):
        return client.post(
            "/api/jobs",
            json={
                "title": "No-op Flag Test",
                "jd_text": "Python developer. Redis caching.",
                "company": "Test",
            },
            headers=_auth_headers(),
        ).json()


def _create_resume() -> dict:
    return client.post(
        "/api/master-resumes",
        json={
            "title": "No-op Resume",
            "content": "Python developer. Java experience.",
        },
        headers=_auth_headers(),
    ).json()


def _diff(original: str, proposed: str) -> DiffItem:
    return DiffItem(
        type="modify",
        original=original,
        proposed=proposed,
        reason="boundary sample",
        confidence="high",
        provenance=original,
        provenance_state="verified",
    )


def _report() -> Report:
    diffs = [
        _diff(REAL_ORIGINAL, "Python developer with Redis caching."),
        _diff(BOM_ORIGINAL, BOM + BOM_ORIGINAL),
        _diff(CONTROL_ORIGINAL, CONTROL_ORIGINAL + U001C),
        _diff(NEL_ORIGINAL, NEL_ORIGINAL + U0085),
    ]
    return Report(
        score=86,
        skills=["Python"],
        model="test-model",
        jd_profile=JDProfile(must_have_skills=["Python"]),
        gap_report=GapReport(missing_keywords=["Redis"]),
        tailored_resume=TailoredResume(
            sections={"experience": "Python developer with Redis caching."},
            diffs=diffs,
        ),
        diffs=diffs,
    )


def _flags_by_original(diffs: list[dict]) -> dict[str, bool]:
    return {diff.get("original"): diff.get("is_noop") for diff in diffs}


def _assert_flag_parity(diffs: list[dict]) -> None:
    for diff in diffs:
        assert isinstance(diff.get("is_noop"), bool)
        assert diff["is_noop"] == is_noop_diff(diff)


def _replay_job_result(session_id: str) -> dict:
    """Return the terminal alignment payload from a replayed stream.

    Reads raw text and splits on ``\\n`` only: httpx's ``iter_lines`` follows
    ``str.splitlines`` and would split on the boundary characters this
    contract exercises (U+001C / U+0085), which browsers do not treat as SSE
    line breaks.
    """
    with client.stream(
        "GET",
        f"/api/workbench/session/{session_id}/events?replay=1",
        headers=_auth_headers(),
    ) as stream:
        body = "".join(stream.iter_text())
    current_event = ""
    for line in body.split("\n"):
        line = line.rstrip("\r")
        if line.startswith("event: "):
            current_event = line.split(" ", 1)[1]
        elif line.startswith("data: ") and current_event == "job.result":
            return json.loads(line[6:])
    raise AssertionError("job.result event was not emitted")


def _run_boundary_job() -> tuple[dict, dict, str]:
    """Queue + execute one workbench run and return (job, resume, session_id)."""
    job = _create_job()
    resume = _create_resume()
    # SSE/workbench reads need the live session a browser would have opened
    # before queueing the run.
    workspace = client.get(
        f"/api/workspace/session/{job['job_id']}",
        headers=_auth_headers(),
    ).json()
    session_id = workspace["session_id"]
    with patch("resualign.api._run_job"), patch(
        "resualign.api.build_config", return_value=_config()
    ):
        queued = client.post(
            f"/api/jobs/{job['job_id']}/workbench",
            json={"master_resume_id": resume["resume_id"]},
            headers=_auth_headers(),
        )
    assert queued.status_code == 202
    with patch("resualign.api.build_config", return_value=_config()), patch(
        "resualign.api.run", return_value=_report()
    ):
        api_module._run_job(queued.json()["job_id"])
    return job, resume, session_id


# -- 标注函数本体 ------------------------------------------------------------


def test_annotate_noop_flags_matches_predicate_and_boundaries():
    diffs = [
        {"type": "modify", "original": REAL_ORIGINAL,
         "proposed": "Python developer with Redis caching."},
        {"type": "modify", "original": BOM_ORIGINAL,
         "proposed": BOM + BOM_ORIGINAL},
        {"type": "modify", "original": CONTROL_ORIGINAL,
         "proposed": CONTROL_ORIGINAL + U001C},
        {"type": "modify", "original": NEL_ORIGINAL,
         "proposed": NEL_ORIGINAL + U0085},
        {"type": "add", "original": "", "proposed": "New skill."},
    ]
    annotated = annotate_noop_flags(diffs)
    assert [diff["is_noop"] for diff in annotated] == [
        False,  # 真改写
        False,  # BOM 不被 strip() 去掉
        True,   # U+001C 是空白
        True,   # U+0085 是空白
        False,  # add 永不 no-op
    ]
    # 只新增 is_noop，其余键值原样；原列表不被就地修改。
    for before, after in zip(diffs, annotated):
        assert set(after) - set(before) == {"is_noop"}
        assert {k: v for k, v in after.items() if k != "is_noop"} == before
    assert all("is_noop" not in diff for diff in diffs)


# -- 四条读取路径 ------------------------------------------------------------


def test_noop_flag_is_on_job_detail_and_not_persisted():
    job, _resume, _session_id = _run_boundary_job()

    detail = client.get(
        f"/api/jobs/{job['job_id']}", headers=_auth_headers()
    ).json()
    _assert_flag_parity(detail["diffs"])
    _assert_flag_parity(detail["invalid_diffs"])

    kept = _flags_by_original(detail["diffs"])
    assert kept[REAL_ORIGINAL] is False
    assert kept[BOM_ORIGINAL] is False

    invalid = _flags_by_original(detail["invalid_diffs"])
    assert invalid[CONTROL_ORIGINAL] is True
    assert invalid[NEL_ORIGINAL] is True
    assert all(diff["is_noop"] is True for diff in detail["invalid_diffs"])

    # AC3/AC8：持久化 JSON 不含 is_noop，读取投影现算。
    user_id = client.get(
        "/api/auth/me", headers=_auth_headers()
    ).json()["user_id"]
    raw = api_module._jobs.get_job(user_id, job["job_id"])
    assert raw["diffs"] and raw["invalid_diffs"]
    for diff in raw["diffs"] + raw["invalid_diffs"]:
        assert "is_noop" not in diff


def test_noop_flag_on_workbench_session_projection():
    _job, _resume, session_id = _run_boundary_job()

    state = client.get(
        f"/api/workbench/session/{session_id}", headers=_auth_headers()
    ).json()
    alignment = state["alignment"]
    _assert_flag_parity(alignment["diffs"])
    _assert_flag_parity(alignment["invalid_diffs"])
    assert _flags_by_original(alignment["diffs"])[BOM_ORIGINAL] is False
    invalid = _flags_by_original(alignment["invalid_diffs"])
    assert invalid[CONTROL_ORIGINAL] is True
    assert invalid[NEL_ORIGINAL] is True


def test_noop_flag_on_workspace_session_historical_rebuild():
    job, _resume, _session_id = _run_boundary_job()
    # 丢弃内存会话，强制走 _session_sections_from_job 的持久化恢复路径。
    api_module._session_store._sessions.clear()

    restored = client.get(
        f"/api/workspace/session/{job['job_id']}", headers=_auth_headers()
    ).json()
    alignment = restored["alignment"]
    _assert_flag_parity(alignment["diffs"])
    _assert_flag_parity(alignment["invalid_diffs"])
    assert _flags_by_original(alignment["diffs"])[REAL_ORIGINAL] is False
    assert _flags_by_original(alignment["diffs"])[BOM_ORIGINAL] is False
    invalid = _flags_by_original(alignment["invalid_diffs"])
    assert invalid[CONTROL_ORIGINAL] is True
    assert invalid[NEL_ORIGINAL] is True


def test_noop_flag_on_sse_job_result():
    _job, _resume, session_id = _run_boundary_job()

    event = _replay_job_result(session_id)
    alignment = event["alignment"]
    _assert_flag_parity(alignment["diffs"])
    _assert_flag_parity(alignment["invalid_diffs"])
    assert _flags_by_original(alignment["diffs"])[BOM_ORIGINAL] is False
    invalid = _flags_by_original(alignment["invalid_diffs"])
    assert invalid[CONTROL_ORIGINAL] is True
    assert invalid[NEL_ORIGINAL] is True
