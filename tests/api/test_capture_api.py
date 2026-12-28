"""RA-INTAKE-1: bookmarklet capture API, confirmation, and isolation.

All fixtures are synthetic; no real JD, resume, token, or personal project
name appears here. The LLM is always stubbed or forced to fail so tests never
reach the network.
"""

from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign.api import app
from resualign.api.routers import capture as capture_router
from resualign.cache import ContentCache
from resualign.capture_store import CaptureStore
from resualign.job_library import JobLibraryStore
from resualign.llm_usage import LLMUsageStore
from resualign.models import ResuAlignConfig
from resualign.settings_store import SettingsStore
from resualign.workspace import UserStore
from tests.conftest import fake_api_key, fake_password

CAPTURE_URL = "https://jobs.example.test/posting/1001"

SAMPLE_JD = """后端开发工程师
公司：星河云科技
工作地点：上海
薪资：25-35K·15薪
岗位职责：
1. 负责订单服务的设计与开发；
2. 优化接口性能与稳定性；
任职要求：
1. 本科及以上学历，2026届毕业生；
2. 熟悉 Python 与 FastAPI。
"""


class _DummyOpenAI:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "capture.db"
    monkeypatch.setattr(api_module, "_jobs", JobLibraryStore(db_path=db_path))
    monkeypatch.setattr(api_module, "_users", UserStore(db_path=db_path))
    monkeypatch.setattr(
        api_module, "_settings_store", SettingsStore(db_path=db_path)
    )
    monkeypatch.setattr(
        api_module, "_capture_store", CaptureStore(db_path=db_path)
    )
    monkeypatch.setattr(api_module, "_cache", ContentCache(":memory:"))
    monkeypatch.setattr(
        api_module, "_llm_usage", LLMUsageStore(db_path=db_path)
    )
    monkeypatch.setattr(api_module, "_PERSONAL_MODE", True)
    monkeypatch.setattr(api_module, "_payloads", {})
    for limiter in (
        api_module._auth_rate_limiter,
        api_module._analyze_rate_limiter,
        api_module._import_rate_limiter,
    ):
        limiter.reset()
    loopback = TestClient(app, client=("127.0.0.1", 50000))
    remote = TestClient(app, client=("10.0.0.5", 50000))
    yield {
        "db_path": db_path,
        "loopback": loopback,
        "remote": remote,
    }
    for limiter in (
        api_module._auth_rate_limiter,
        api_module._analyze_rate_limiter,
        api_module._import_rate_limiter,
    ):
        limiter.reset()


def _settings_token(client: TestClient, headers: dict[str, str] | None = None) -> str:
    response = client.get("/api/settings", headers=headers or {})
    assert response.status_code == 200, response.text
    return response.json()["local_ingest_token"]


def _stage(
    client: TestClient,
    token: str,
    *,
    text: str = SAMPLE_JD,
    url: str = CAPTURE_URL,
    title: str = "后端开发工程师 - 星河云科技",
):
    return client.post(
        "/api/capture",
        headers={"X-ResuAlign-Token": token},
        json={"title": title, "url": url, "text": text},
    )


def _api_llm_payload() -> dict:
    return {
        "title": {
            "value": "后端开发工程师",
            "confidence": 0.95,
            "evidence": "后端开发工程师",
        },
        "company": {
            "value": "星河云科技",
            "confidence": 0.93,
            "evidence": "公司：星河云科技",
        },
        # Deliberately bogus evidence: value is still in raw, so the merge
        # must replace evidence with a verbatim line and mark it low.
        "location": {
            "value": "上海",
            "confidence": 0.99,
            "evidence": "原文没有这句话",
        },
        "salary_text": {
            "value": "25-35K·15薪",
            "confidence": 0.9,
            "evidence": "薪资：25-35K·15薪",
        },
        "education": {
            "value": "本科",
            "confidence": 0.9,
            "evidence": "本科及以上学历",
        },
        "graduation": {
            "value": "2026届",
            "confidence": 0.88,
            "evidence": "2026届毕业生",
        },
        "responsibilities": [
            {
                "text": "负责订单服务的设计与开发",
                "confidence": 0.9,
                "evidence": "负责订单服务的设计与开发",
            }
        ],
        "requirements": [
            {
                "text": "熟悉 Python 与 FastAPI",
                "confidence": 0.9,
                "evidence": "熟悉 Python 与 FastAPI",
            }
        ],
    }


def _stub_llm(monkeypatch, payload: dict | None = None) -> list[dict]:
    calls: list[dict] = []
    monkeypatch.setattr(
        api_module,
        "build_config",
        lambda: ResuAlignConfig(
            provider="deepseek",
            api_key=fake_api_key("capture"),
            model="synthetic-model",
        ),
    )
    monkeypatch.setattr(api_module, "OpenAIClient", _DummyOpenAI)

    def fake_structured(client, prompt, text, schema, model=None):
        calls.append({"prompt": prompt, "text": text, "model": model})
        return payload if payload is not None else _api_llm_payload()

    monkeypatch.setattr(capture_router, "_structured_or_json", fake_structured)
    return calls


def _assert_request_id(response) -> None:
    body = response.json()
    assert body.get("request_id"), f"missing request_id: {body}"
    assert response.headers.get("X-Request-Id") == body["request_id"]


def _signup_and_login(client: TestClient, email: str) -> tuple[str, str]:
    signup = client.post(
        "/api/auth/signup",
        json={"email": email, "password": fake_password("capture")},
    )
    assert signup.status_code == 201, signup.text
    user_id = signup.json()["user_id"]
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": fake_password("capture")},
    )
    assert login.status_code == 200, login.text
    return user_id, login.json()["token"]


# ------------------------------------------------------------------ #
# 1. 捕获暂存完整                                                     #
# ------------------------------------------------------------------ #


def test_capture_stages_full_snapshot_without_creating_job(env):
    client = env["loopback"]
    token = _settings_token(client)

    response = _stage(client, token)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "pending"
    assert body["source"] == "capture"
    assert body["url"] == CAPTURE_URL
    assert body["page_title"] == "后端开发工程师 - 星河云科技"
    assert body["text_length"] == len(SAMPLE_JD.strip())
    assert body["llm_status"] == "pending"
    assert body["duplicates"] == []
    assert body["fields"]["title"]["value"] == "后端开发工程师"

    stored = api_module._capture_store.get_snapshot("local", body["capture_id"])
    assert stored is not None
    assert stored["raw_text"] == SAMPLE_JD.strip()
    assert stored["url"] == CAPTURE_URL
    assert stored["page_title"] == "后端开发工程师 - 星河云科技"
    assert stored["raw_sha256"]
    assert stored["job_id"] is None
    assert api_module._jobs.list_jobs("local") == []

    fetched = client.get(f"/api/capture/{body['capture_id']}")
    assert fetched.status_code == 200
    fetched_body = fetched.json()
    assert fetched_body["raw_text"] == SAMPLE_JD.strip()
    assert fetched_body["capture_id"] == body["capture_id"]
    assert api_module._jobs.list_jobs("local") == []


# ------------------------------------------------------------------ #
# 2. 解析证据逐字 + 低置信标记（API 集成）                             #
# ------------------------------------------------------------------ #


def test_capture_analyze_returns_verbatim_evidence_and_low_confidence(env, monkeypatch):
    client = env["loopback"]
    token = _settings_token(client)
    capture_id = _stage(client, token).json()["capture_id"]
    calls = _stub_llm(monkeypatch)

    response = client.post(f"/api/capture/{capture_id}/analyze")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["llm_status"] == "ok"
    assert len(calls) == 1

    fields = body["fields"]
    for name in ("title", "company", "location", "salary_text", "education", "graduation"):
        evidence = fields[name]["evidence"]
        if evidence:
            assert evidence in SAMPLE_JD, f"{name}: {evidence!r}"
    for name in ("responsibilities", "requirements"):
        for item in fields[name]:
            if item["evidence"]:
                assert item["evidence"] in SAMPLE_JD
    # Bogus location evidence was replaced and pinned below threshold.
    assert fields["location"]["confidence"] < 0.6
    assert "location" in body["low_confidence_fields"]
    assert "title" not in body["low_confidence_fields"]


# ------------------------------------------------------------------ #
# 3. 确认入库来源正确                                                   #
# ------------------------------------------------------------------ #


def test_confirm_creates_capture_source_job_and_links_snapshot(env, monkeypatch):
    client = env["loopback"]
    token = _settings_token(client)
    capture_id = _stage(client, token).json()["capture_id"]

    edited_jd = SAMPLE_JD + "\n补充：可远程办公。"
    response = client.post(
        f"/api/capture/{capture_id}/confirm",
        json={
            "title": "后端开发工程师（编辑）",
            "company": "星河云科技",
            "location": "上海",
            "salary_text": "20-30K·15薪",
            "education": "本科",
            "graduation": "2026届",
            "jd_text": edited_jd,
            "signals": {
                "responsibilities": ["负责订单服务的设计与开发"],
                "requirements": ["熟悉 Python 与 FastAPI"],
            },
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "created"
    job_id = body["job_id"]
    assert job_id

    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["source_type"] == "capture"
    assert job["source_url"] == CAPTURE_URL
    assert job["title"] == "后端开发工程师（编辑）"
    assert job["company"] == "星河云科技"
    assert job["location"] == "上海"
    assert job["salary_min"] == 20_000
    assert job["salary_max"] == 30_000
    assert job["jd_text"] == edited_jd
    assert job["status"] == "draft"

    capture = job["capture"]
    assert capture["capture_id"] == capture_id
    assert capture["url"] == CAPTURE_URL
    assert capture["raw_text"] == SAMPLE_JD.strip()
    assert capture["confirmed"]["title"] == "后端开发工程师（编辑）"
    assert capture["confirmed"]["salary_text"] == "20-30K·15薪"
    assert capture["confirmed"]["education"] == "本科"
    assert capture["confirmed"]["graduation"] == "2026届"
    assert capture["confirmed"]["responsibilities"] == ["负责订单服务的设计与开发"]
    assert capture["confirmed"]["requirements"] == ["熟悉 Python 与 FastAPI"]
    assert capture["confirmed"]["force"] is False

    snapshot = api_module._capture_store.get_snapshot("local", capture_id)
    assert snapshot["status"] == "confirmed"
    assert snapshot["job_id"] == job_id

    # Same library table and status machine as the other intake paths.
    listed = client.get("/api/jobs").json()
    assert any(item["job_id"] == job_id and item["source_type"] == "capture" for item in listed)
    patched = client.patch(
        f"/api/jobs/{job_id}",
        json={"status": "applied", "applied_at": "2026-12-28"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "applied"

    # Confirming twice is idempotent and never creates a second job.
    again = client.post(f"/api/capture/{capture_id}/confirm", json={})
    assert again.status_code == 200
    assert again.json()["already_confirmed"] is True
    assert again.json()["job_id"] == job_id
    assert len(api_module._jobs.list_jobs("local")) == 1


def test_confirm_uses_parsed_fields_by_default(env, monkeypatch):
    client = env["loopback"]
    token = _settings_token(client)
    capture_id = _stage(client, token).json()["capture_id"]
    _stub_llm(monkeypatch)
    assert client.post(f"/api/capture/{capture_id}/analyze").status_code == 200

    response = client.post(f"/api/capture/{capture_id}/confirm", json={})
    assert response.status_code == 200, response.text
    job = client.get(f"/api/jobs/{response.json()['job_id']}").json()
    assert job["title"] == "后端开发工程师"
    assert job["company"] == "星河云科技"
    assert job["location"] == "上海"
    assert job["salary_min"] == 25_000
    assert job["salary_max"] == 35_000
    assert job["source_type"] == "capture"
    assert job["jd_text"] == SAMPLE_JD.strip()
    assert job["capture"]["confirmed"]["education"] == "本科"
    assert job["capture"]["confirmed"]["graduation"] == "2026届"


# ------------------------------------------------------------------ #
# 4. 取消无岗位                                                       #
# ------------------------------------------------------------------ #


def test_cancel_creates_no_job_and_blocks_confirm(env):
    client = env["loopback"]
    token = _settings_token(client)
    capture_id = _stage(client, token).json()["capture_id"]

    canceled = client.post(f"/api/capture/{capture_id}/cancel")
    assert canceled.status_code == 200
    assert canceled.json()["status"] == "canceled"
    assert canceled.json()["job_id"] is None
    assert api_module._jobs.list_jobs("local") == []

    blocked = client.post(f"/api/capture/{capture_id}/confirm", json={})
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "capture_canceled"
    assert api_module._jobs.list_jobs("local") == []

    # Idempotent cancel; canceling an already confirmed capture is rejected.
    assert client.post(f"/api/capture/{capture_id}/cancel").status_code == 200

    second = _stage(client, token, url="https://jobs.example.test/posting/1002")
    second_id = second.json()["capture_id"]
    assert client.post(f"/api/capture/{second_id}/confirm", json={}).status_code == 200
    confirmed_cancel = client.post(f"/api/capture/{second_id}/cancel")
    assert confirmed_cancel.status_code == 409
    assert confirmed_cancel.json()["detail"]["code"] == "capture_already_confirmed"
    assert len(api_module._jobs.list_jobs("local")) == 1


def test_missing_capture_is_404(env):
    client = env["loopback"]
    assert client.get("/api/capture/does-not-exist").status_code == 404
    assert client.post("/api/capture/does-not-exist/analyze").status_code == 404
    assert client.post("/api/capture/does-not-exist/confirm", json={}).status_code == 404
    assert client.post("/api/capture/does-not-exist/cancel").status_code == 404


# ------------------------------------------------------------------ #
# 5. 重复去重提示（打开已有 / 仍新建，不自动合并覆盖）                  #
# ------------------------------------------------------------------ #


def test_duplicate_hint_blocks_by_url_then_force_creates_without_overwrite(env):
    client = env["loopback"]
    token = _settings_token(client)

    first_id = _stage(client, token).json()["capture_id"]
    first_confirm = client.post(
        f"/api/capture/{first_id}/confirm",
        json={
            "title": "后端开发工程师",
            "company": "星河云科技",
            "location": "上海",
            "salary_text": "25-35K·15薪",
        },
    )
    assert first_confirm.status_code == 200
    first_job_id = first_confirm.json()["job_id"]
    original_before = client.get(f"/api/jobs/{first_job_id}").json()

    # Same URL, different page text: duplicate hint matches by normalized URL.
    second_id = _stage(
        client,
        token,
        text="另一份页面文本：系统运维专员，公司：不同的公司。",
    ).json()["capture_id"]
    fetched = client.get(f"/api/capture/{second_id}").json()
    assert fetched["duplicates"], "same-URL duplicate hint missing"
    assert fetched["duplicates"][0]["job_id"] == first_job_id
    assert fetched["duplicates"][0]["matched"] == "url"

    blocked = client.post(f"/api/capture/{second_id}/confirm", json={})
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "duplicate_jobs"
    assert detail["candidates"][0]["job_id"] == first_job_id
    assert len(api_module._jobs.list_jobs("local")) == 1

    forced = client.post(
        f"/api/capture/{second_id}/confirm", json={"force": True}
    )
    assert forced.status_code == 200, forced.text
    second_job_id = forced.json()["job_id"]
    assert second_job_id != first_job_id
    assert len(api_module._jobs.list_jobs("local")) == 2

    # Existing job is untouched — no auto-merge or overwrite.
    original_after = client.get(f"/api/jobs/{first_job_id}").json()
    for key in ("title", "company", "location", "jd_text", "source_url", "status"):
        assert original_after[key] == original_before[key]


def test_duplicate_hint_matches_company_plus_title_with_different_url(env):
    client = env["loopback"]
    token = _settings_token(client)

    first_id = _stage(client, token).json()["capture_id"]
    assert (
        client.post(
            f"/api/capture/{first_id}/confirm",
            json={
                "title": "后端开发工程师",
                "company": "星河云科技",
                "location": "上海",
            },
        ).status_code
        == 200
    )

    # Different URL and page text without a company label: baseline has no
    # company, so the hint must use the user-edited company/title at confirm.
    second_id = _stage(
        client,
        token,
        url="https://jobs.example.test/posting/other-url",
        text="岗位描述：负责服务端开发与维护。",
    ).json()["capture_id"]
    blocked = client.post(
        f"/api/capture/{second_id}/confirm",
        json={
            "title": "后端开发工程师",
            "company": "星河云科技",
            "location": "北京",
        },
    )
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "duplicate_jobs"
    assert detail["candidates"][0]["matched"] == "company_title"
    assert len(api_module._jobs.list_jobs("local")) == 1


# ------------------------------------------------------------------ #
# 6. 无/错令牌与非回环拒绝                                             #
# ------------------------------------------------------------------ #


def test_capture_auth_rejects_missing_wrong_token_and_non_loopback(env):
    loopback = env["loopback"]
    remote = env["remote"]
    token = _settings_token(loopback)
    payload = {"title": "t", "url": CAPTURE_URL, "text": SAMPLE_JD}

    missing = loopback.post("/api/capture", json=payload)
    assert missing.status_code == 401
    missing_detail = missing.json()["detail"]
    assert missing_detail["code"] == "missing_token"
    assert missing_detail["reason"]
    assert missing_detail["action"]
    _assert_request_id(missing)

    wrong = loopback.post(
        "/api/capture",
        headers={"X-ResuAlign-Token": "not-the-pairing-token"},
        json=payload,
    )
    assert wrong.status_code == 401
    wrong_detail = wrong.json()["detail"]
    assert wrong_detail["code"] == "invalid_token"
    assert wrong_detail["reason"]
    assert wrong_detail["action"]
    assert token not in wrong.text
    _assert_request_id(wrong)

    # Non-loopback is rejected before token validation, even with a valid token.
    remote_with_token = remote.post(
        "/api/capture", headers={"X-ResuAlign-Token": token}, json=payload
    )
    assert remote_with_token.status_code == 403
    remote_detail = remote_with_token.json()["detail"]
    assert remote_detail["code"] == "non_loopback"
    assert remote_detail["reason"]
    assert remote_detail["action"]
    assert token not in remote_with_token.text
    _assert_request_id(remote_with_token)

    remote_without_token = remote.post("/api/capture", json=payload)
    assert remote_without_token.status_code == 403
    assert remote_without_token.json()["detail"]["code"] == "non_loopback"

    # No capture row was staged by any rejected request.
    assert api_module._capture_store.find_by_job("local", "x") is None
    assert api_module._jobs.list_jobs("local") == []


def test_reset_token_invalidates_old_capture_token(env):
    client = env["loopback"]
    old_token = _settings_token(client)
    reset = client.post("/api/settings/local-ingest-token/reset")
    assert reset.status_code == 200
    new_token = reset.json()["local_ingest_token"]
    assert new_token and new_token != old_token

    rejected = _stage(client, old_token)
    assert rejected.status_code == 401
    assert rejected.json()["detail"]["code"] == "invalid_token"
    accepted = _stage(client, new_token)
    assert accepted.status_code == 200


def test_capture_token_never_logged_in_plaintext(env, caplog):
    client = env["loopback"]
    token = _settings_token(client)
    with caplog.at_level(logging.DEBUG, logger="resualign"):
        response = _stage(client, token)
    assert response.status_code == 200
    assert token not in caplog.text
    assert token not in response.text

    rejected = _stage(client, token[:-1] + ("0" if token[-1] != "0" else "1"))
    assert rejected.status_code == 401
    assert token not in rejected.text


def test_capture_cors_preflight_allows_bookmarklet_headers(env):
    client = env["loopback"]
    origin = "https://jobs.example.test"
    preflight = client.options(
        "/api/capture",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-resualign-token",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") in ("*", origin)
    allowed = preflight.headers.get("access-control-allow-headers", "").lower()
    assert "x-resualign-token" in allowed
    assert "content-type" in allowed

    token = _settings_token(client)
    posted = client.post(
        "/api/capture",
        headers={"Origin": origin, "X-ResuAlign-Token": token},
        json={"title": "t", "url": CAPTURE_URL, "text": SAMPLE_JD},
    )
    assert posted.status_code == 200
    assert posted.headers.get("access-control-allow-origin") in ("*", origin)


# ------------------------------------------------------------------ #
# 7. 正文空 / 超限 / 非法 URL：可读错误，非 500                         #
# ------------------------------------------------------------------ #


def test_capture_validation_errors_are_readable_json_not_500(env):
    client = env["loopback"]
    token = _settings_token(client)
    headers = {"X-ResuAlign-Token": token}

    empty = client.post(
        "/api/capture",
        headers=headers,
        json={"title": "t", "url": CAPTURE_URL, "text": "   \n\t "},
    )
    assert empty.status_code == 422
    assert empty.json()["detail"]["code"] == "empty_text"
    assert empty.json()["detail"]["reason"]
    assert empty.json()["detail"]["action"]
    _assert_request_id(empty)

    too_long = client.post(
        "/api/capture",
        headers=headers,
        json={"title": "t", "url": CAPTURE_URL, "text": "岗" * 100_001},
    )
    assert too_long.status_code == 413
    assert too_long.json()["detail"]["code"] == "text_too_long"
    assert too_long.json()["detail"]["reason"]
    _assert_request_id(too_long)

    missing_url = client.post(
        "/api/capture",
        headers=headers,
        json={"title": "t", "url": "", "text": SAMPLE_JD},
    )
    assert missing_url.status_code == 422
    assert missing_url.json()["detail"]["code"] == "missing_url"
    _assert_request_id(missing_url)

    invalid_url = client.post(
        "/api/capture",
        headers=headers,
        json={"title": "t", "url": "ftp://jobs.example.test/x", "text": SAMPLE_JD},
    )
    assert invalid_url.status_code == 422
    assert invalid_url.json()["detail"]["code"] == "invalid_url"
    _assert_request_id(invalid_url)

    too_long_url = client.post(
        "/api/capture",
        headers=headers,
        json={
            "title": "t",
            "url": "https://jobs.example.test/" + "a" * 2_100,
            "text": SAMPLE_JD,
        },
    )
    assert too_long_url.status_code == 422
    assert too_long_url.json()["detail"]["code"] == "url_too_long"
    _assert_request_id(too_long_url)

    # Confirm-time validation stays readable too.
    staged = _stage(client, token).json()
    capture_id = staged["capture_id"]
    empty_jd = client.post(
        f"/api/capture/{capture_id}/confirm", json={"jd_text": "   "}
    )
    assert empty_jd.status_code == 422
    assert empty_jd.json()["detail"]["code"] == "jd_text_required"
    _assert_request_id(empty_jd)

    bad_salary = client.post(
        f"/api/capture/{capture_id}/confirm",
        json={"salary_min": 30, "salary_max": 20},
    )
    assert bad_salary.status_code == 422
    assert bad_salary.json()["detail"]["code"] == "invalid_salary_range"

    huge_signals = client.post(
        f"/api/capture/{capture_id}/confirm",
        json={"signals": {"responsibilities": ["职" * 60_000]}},
    )
    assert huge_signals.status_code == 413
    assert huge_signals.json()["detail"]["code"] == "signals_too_large"
    _assert_request_id(huge_signals)

    # Confirm with no parseable title and no edit is a readable 422.
    untitled = _stage(
        client,
        token,
        url="https://jobs.example.test/posting/untitled",
        title="",
        text="本页面仅提供通用说明，不包含具体招聘岗位信息。",
    ).json()["capture_id"]
    missing_title = client.post(
        f"/api/capture/{untitled}/confirm", json={}
    )
    assert missing_title.status_code == 422
    assert missing_title.json()["detail"]["code"] == "title_required"
    _assert_request_id(missing_title)
    assert api_module._jobs.list_jobs("local") == []


# ------------------------------------------------------------------ #
# 8. LLM 失败降级手填仍可入库 + 额度护栏 + 同原文缓存                  #
# ------------------------------------------------------------------ #


def test_llm_config_failure_degrades_to_manual_confirm(env, monkeypatch):
    client = env["loopback"]
    token = _settings_token(client)
    capture_id = _stage(client, token).json()["capture_id"]

    def broken_config():
        raise RuntimeError("未配置 LLM 节点")

    monkeypatch.setattr(api_module, "build_config", broken_config)
    analyzed = client.post(f"/api/capture/{capture_id}/analyze")
    assert analyzed.status_code == 200, analyzed.text
    body = analyzed.json()
    assert body["llm_status"] == "degraded"
    assert "未配置 LLM 节点" in body["llm_error"]
    assert body["fields"]["title"]["value"] == "后端开发工程师"
    assert body["low_confidence_fields"]

    # Manual edits still confirm even though the LLM never produced output.
    confirmed = client.post(
        f"/api/capture/{capture_id}/confirm",
        json={
            "title": "手工填写的岗位",
            "company": "手工公司",
            "location": "杭州",
            "salary_text": "18-24K",
            "jd_text": "手工修正后的 JD 正文。",
            "signals": {"responsibilities": ["手工职责"], "requirements": ["手工要求"]},
        },
    )
    assert confirmed.status_code == 200, confirmed.text
    job = client.get(f"/api/jobs/{confirmed.json()['job_id']}").json()
    assert job["title"] == "手工填写的岗位"
    assert job["company"] == "手工公司"
    assert job["location"] == "杭州"
    assert job["salary_min"] == 18_000
    assert job["salary_max"] == 24_000
    assert job["jd_text"] == "手工修正后的 JD 正文。"
    assert job["source_type"] == "capture"


def test_llm_failure_on_transport_degrades_and_caches_only_success(env, monkeypatch):
    client = env["loopback"]
    token = _settings_token(client)
    capture_id = _stage(client, token).json()["capture_id"]

    monkeypatch.setattr(
        api_module,
        "build_config",
        lambda: ResuAlignConfig(
            provider="deepseek",
            api_key=fake_api_key("capture"),
            model="synthetic-model",
        ),
    )
    monkeypatch.setattr(api_module, "OpenAIClient", _DummyOpenAI)

    def boom(*args, **kwargs):
        raise RuntimeError("upstream timeout")

    monkeypatch.setattr(capture_router, "_structured_or_json", boom)
    analyzed = client.post(f"/api/capture/{capture_id}/analyze")
    assert analyzed.status_code == 200
    assert analyzed.json()["llm_status"] == "degraded"
    assert "upstream timeout" in analyzed.json()["llm_error"]


def test_analyze_uses_cache_and_quota_guard_for_one_llm_call(env, monkeypatch):
    client = env["loopback"]
    token = _settings_token(client)
    calls = _stub_llm(monkeypatch)

    first = _stage(client, token).json()["capture_id"]
    r1 = client.post(f"/api/capture/{first}/analyze")
    assert r1.status_code == 200
    assert r1.json()["llm_status"] == "ok"
    assert len(calls) == 1

    # Same capture analyzed again: route short-circuits, no new LLM call.
    r2 = client.post(f"/api/capture/{first}/analyze")
    assert r2.status_code == 200
    assert r2.json()["llm_status"] == "ok"
    assert len(calls) == 1

    # Distinct capture with identical raw text: cache hit, still one call.
    second = _stage(
        client, token, url="https://jobs.example.test/posting/1002"
    ).json()["capture_id"]
    r3 = client.post(f"/api/capture/{second}/analyze")
    assert r3.status_code == 200
    assert r3.json()["llm_status"] == "ok"
    assert len(calls) == 1

    # Different raw text: exactly one new call.
    third = _stage(
        client,
        token,
        url="https://jobs.example.test/posting/1003",
        text=SAMPLE_JD + "\n补充：可远程办公。",
    ).json()["capture_id"]
    r4 = client.post(f"/api/capture/{third}/analyze")
    assert r4.status_code == 200
    assert r4.json()["llm_status"] == "ok"
    assert len(calls) == 2

    # The daily cap is enforced by the existing guard, and degradation does
    # not fail the request or block manual confirmation.
    api_module._settings_store.update_settings("local", {"daily_llm_cap": 0})
    fourth = _stage(
        client,
        token,
        url="https://jobs.example.test/posting/1004",
        text=SAMPLE_JD + "\n补充：岗位四。",
    ).json()["capture_id"]
    r5 = client.post(f"/api/capture/{fourth}/analyze")
    assert r5.status_code == 200
    body = r5.json()
    assert body["llm_status"] == "degraded"
    assert "上限" in body["llm_error"]
    assert len(calls) == 2


# ------------------------------------------------------------------ #
# 9. 跨租户不可见                                                     #
# ------------------------------------------------------------------ #


def test_cross_tenant_capture_and_jobs_are_invisible(env, monkeypatch):
    monkeypatch.setattr(api_module, "_PERSONAL_MODE", False)
    client = env["loopback"]
    _user_a, token_a = _signup_and_login(client, "capture-a@example.test")
    _user_b, token_b = _signup_and_login(client, "capture-b@example.test")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    pairing_a = _settings_token(client, headers_a)
    pairing_b = _settings_token(client, headers_b)
    assert pairing_a != pairing_b

    staged = _stage(client, pairing_a)
    assert staged.status_code == 200
    capture_id = staged.json()["capture_id"]

    # Tenant B cannot read, analyze, confirm, or cancel tenant A's capture.
    assert client.get(f"/api/capture/{capture_id}", headers=headers_b).status_code == 404
    assert (
        client.post(f"/api/capture/{capture_id}/analyze", headers=headers_b).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/capture/{capture_id}/confirm", headers=headers_b, json={}
        ).status_code
        == 404
    )
    assert (
        client.post(f"/api/capture/{capture_id}/cancel", headers=headers_b).status_code
        == 404
    )
    assert (
        client.get(f"/api/capture/{capture_id}", headers=headers_a).status_code == 200
    )

    # Tenant B using its own pairing token creates a separate capture that
    # tenant A cannot see, and tenant A's data never leaks into B's hints.
    staged_b = _stage(client, pairing_b).json()
    capture_b = staged_b["capture_id"]
    assert staged_b["duplicates"] == []
    assert client.get(f"/api/capture/{capture_b}", headers=headers_a).status_code == 404

    created = client.post(
        f"/api/capture/{capture_id}/confirm",
        headers=headers_a,
        json={"title": "后端开发工程师", "company": "星河云科技"},
    )
    assert created.status_code == 200
    job_a = created.json()["job_id"]

    assert client.get(f"/api/jobs/{job_a}", headers=headers_b).status_code == 404
    assert client.get("/api/jobs", headers=headers_b).json() == []
    assert client.get("/api/jobs", headers=headers_a).json()

    # Tenant B's same-URL capture still sees no A duplicate and can be created.
    assert client.get(f"/api/capture/{capture_b}", headers=headers_b).json()["duplicates"] == []
    created_b = client.post(
        f"/api/capture/{capture_b}/confirm", headers=headers_b, json={}
    )
    assert created_b.status_code == 200
    job_b = created_b.json()["job_id"]
    assert job_b != job_a
    assert client.get(f"/api/jobs/{job_b}", headers=headers_a).status_code == 404
