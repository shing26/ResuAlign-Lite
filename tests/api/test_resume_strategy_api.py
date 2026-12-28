"""RA-STRATEGY-1: read-only resume-strategy API surface.

Covers the route contract: 200 strategy object, explicit error codes for a
missing job / missing JD body / tenant without master resumes (never 500),
LLM failure degrading to 200 with ``degraded=true``, read-only guarantees
(``workbench_resume_id`` and job status unchanged, cross-tenant invisible),
and cache behavior (a cache hit does not re-call the LLM; a prompt-version
change invalidates the cache). Synthetic fixtures only.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

import resualign.api as api_module
from resualign import strategy as strategy_module
from resualign.api import app
from resualign.api.services.cost_guard import record_daily_llm_usage
from resualign.cache import ContentCache
from resualign.engine.llm import register_daily_usage_recorder
from resualign.jobs import JobRegistry
from resualign.llm_usage import LLMUsageStore
from resualign.settings_store import SettingsStore
from resualign.workspace import (
    JobLibraryStore,
    MasterResumeStore,
    UserStore,
)
from tests.conftest import fake_api_key, fake_password

client = TestClient(app)
_auth_cache = None
_other_cache = None

JD_SINGLE_AI = (
    "职位：AI 应用开发工程师。负责构建对话式 AI Agent，开发多轮对话系统，"
    "集成大模型 API 与知识库检索。要求：精通 Python。"
)
JD_COMPOSITE = (
    "职位：AI 应用与 Java 后端工程师。负责构建对话式 AI Agent 产品，同时负责"
    "高并发 Java 后端服务，使用 Spring Boot 开发，处理海量请求与消息队列。"
)
RESUME_CONTENT = (
    "# 张三\n"
    "## 项目经历\n"
    "### 智能客服平台\n"
    "- 构建对话式 AI 客服，集成大模型 API\n"
    "### 电商后端服务\n"
    "- 使用 Java 与 Spring Boot 开发高并发服务\n"
    "## 技能\n"
    "Python、Java、Spring Boot、Docker"
)


def _config(api_key=fake_api_key("strategy"), model="test-model"):
    from resualign.models import ResuAlignConfig

    return ResuAlignConfig(
        provider="deepseek",
        api_key=api_key,
        model=model,
    )


@pytest.fixture(autouse=True)
def temp_stores(tmp_path, monkeypatch):
    global _auth_cache
    global _other_cache
    saved = {
        "registry": api_module._registry,
        "users": api_module._users,
        "resumes": api_module._resumes,
        "applications": api_module._applications,
        "jobs": api_module._jobs,
        "personal_mode": api_module._PERSONAL_MODE,
        "settings": api_module._settings_store,
        "llm_usage": api_module._llm_usage,
        "cache": api_module._cache,
        "payloads": api_module._payloads,
        "import_batches": api_module._import_batches,
    }
    db_path = tmp_path / "strategy.db"
    api_module._registry = JobRegistry(db_path=db_path)
    api_module._users = UserStore(db_path=db_path)
    api_module._resumes = MasterResumeStore(db_path=db_path)
    api_module._applications = api_module._applications.__class__(
        db_path=db_path
    )
    api_module._jobs = JobLibraryStore(db_path=db_path)
    api_module._settings_store = SettingsStore(db_path=db_path)
    api_module._llm_usage = LLMUsageStore(db_path=db_path)
    api_module._PERSONAL_MODE = False
    api_module._payloads = {}
    api_module._import_batches = {}
    api_module._cache = ContentCache(db_path=tmp_path / "content-cache.db")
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
    api_module._settings_store = saved["settings"]
    api_module._llm_usage = saved["llm_usage"]
    api_module._PERSONAL_MODE = saved["personal_mode"]
    api_module._payloads = saved["payloads"]
    api_module._import_batches = saved["import_batches"]
    api_module._cache = saved["cache"]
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
        json={"email": "strategy@example.com", "password": fake_password("s1")},
    )
    assert r.status_code == 201
    r = client.post(
        "/api/auth/login",
        json={"email": "strategy@example.com", "password": fake_password("s1")},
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
        json={"email": "other@example.com", "password": fake_password("s2")},
    )
    assert r.status_code == 201
    r = client.post(
        "/api/auth/login",
        json={"email": "other@example.com", "password": fake_password("s2")},
    )
    assert r.status_code == 200
    _other_cache = {"Authorization": f"Bearer {r.json()['token']}"}
    return _other_cache


def _user_id():
    r = client.get("/api/auth/me", headers=_auth_headers())
    return r.json()["user_id"]


def _create_job(jd_text, **overrides):
    return api_module._jobs.create_job(
        _user_id(), title="策略测试岗位", jd_text=jd_text, **overrides
    )


def _create_resume(title="策略测试简历", content=RESUME_CONTENT):
    return api_module._resumes.create_master_resume(
        _user_id(), title, content
    )


def _strategy_payload(jd_text=JD_COMPOSITE, **overrides):
    payload = {
        "complexity": "composite",
        "direction_composition": [
            {
                "direction": "AI 应用/Agent",
                "weight": "primary",
                "evidence": ["构建对话式 AI Agent 产品"],
            },
            {
                "direction": "Java 后端",
                "weight": "secondary",
                "evidence": ["高并发 Java 后端服务", "Spring Boot 开发"],
            },
        ],
        "recommended_project_count": 3,
        "recommended_master_resume_id": None,
        "recommended_master_resume_title": None,
        "project_coverage": [],
        "intent_line_suggestion": "AI 应用与 Java 后端开发经验",
        "skill_order_suggestion": ["Java", "Spring Boot", "Python"],
        "rationale": "复合方向，3 个项目覆盖两个方向。",
        "risks": [],
        "confidence": "high",
    }
    payload.update(overrides)
    return payload


def _install_fake_llm(monkeypatch, payload):
    """Route the strategy LLM call to a fake returning ``payload``."""
    calls = {"count": 0}

    class _FakeClient:
        model = "test-model"

        def __init__(self, raw):
            self.raw = raw
            self.calls = 0

        def chat_structured(self, system, user, schema_model, model=None):
            self.calls += 1
            return self.raw

        def chat_json(self, system, user, model=None):
            self.calls += 1
            return self.raw

    def _fake_call_with_role(role, fn, node_store, tenant_id, *, fn_kwargs=None):
        calls["count"] += 1
        return (
            strategy_module._strategy_llm(
                _FakeClient(payload), **(fn_kwargs or {})
            ),
            {"role": role},
        )

    # A real role node exists so the outer cache key resolves to the node
    # model (the endpoint never uses the global config model for the key).
    api_module._llm_nodes.create_node(
        _user_id(),
        name="fake-strategy-node",
        provider="openai",
        model="test-model",
        base_url="https://fake-strategy.test/v1",
        api_key=fake_api_key("node"),
        is_active=True,
    )
    monkeypatch.setattr(strategy_module, "call_with_role", _fake_call_with_role)
    monkeypatch.setattr(
        api_module, "build_config", lambda: _config()
    )
    return calls


def _job_row(job_id):
    return api_module._jobs.get_job(_user_id(), job_id)


def _single_payload(resume):
    return {
        "complexity": "single",
        "direction_composition": [
            {
                "direction": "AI 应用/Agent",
                "weight": "primary",
                "evidence": ["构建对话式 AI Agent", "集成大模型 API"],
            }
        ],
        "recommended_project_count": 2,
        "recommended_master_resume_id": resume["resume_id"],
        "recommended_master_resume_title": resume["title"],
        "project_coverage": [
            {
                "project": "智能客服平台",
                "direction": "AI 应用/Agent",
                "reason": "直接对应 AI 应用方向",
            },
            {
                "project": "电商后端服务",
                "direction": "Java 后端",
                "reason": "展示后端工程能力",
            },
        ],
        "intent_line_suggestion": "AI 应用与对话系统开发经验",
        "skill_order_suggestion": ["Python", "Docker"],
        "rationale": "单一 AI 应用方向，2 个项目深写。",
        "risks": [],
        "confidence": "high",
    }


def _chat_response(payload):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(payload, ensure_ascii=False),
                },
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 50},
    }


def _create_role_node(model, name="role-node"):
    return api_module._llm_nodes.create_node(
        _user_id(),
        name=name,
        provider="openai",
        model=model,
        base_url="https://fake-llm.test/v1",
        api_key=fake_api_key("node"),
        is_active=True,
    )


def test_resume_strategy_route_is_registered():
    from resualign.api.routers.jobs import router

    paths = [route.path for route in router.routes if getattr(route, "path", None)]
    assert "/api/jobs/{job_id}/resume-strategy" in paths


def test_strategy_returns_200_with_fixed_fields(monkeypatch):
    resume = _create_resume()
    job = _create_job(JD_COMPOSITE)
    api_module._jobs.update_job(
        _user_id(), job["job_id"], workbench_resume_id=resume["resume_id"]
    )
    payload = _strategy_payload()
    payload["recommended_master_resume_id"] = resume["resume_id"]
    payload["recommended_master_resume_title"] = resume["title"]
    payload["project_coverage"] = [
        {
            "project": "智能客服平台",
            "direction": "AI 应用/Agent",
            "reason": "覆盖 AI 应用方向",
        },
        {
            "project": "电商后端服务",
            "direction": "Java 后端",
            "reason": "覆盖后端方向",
        },
    ]
    _install_fake_llm(monkeypatch, payload)
    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["complexity"] == "composite"
    assert body["recommended_project_count"] == 3
    assert body["recommended_master_resume_id"] == resume["resume_id"]
    assert body["recommended_master_resume_title"] == resume["title"]
    assert {item["direction"] for item in body["project_coverage"]} == {
        "AI 应用/Agent",
        "Java 后端",
    }
    assert body["intent_line_suggestion"]
    assert body["skill_order_suggestion"]
    assert body["rationale"]
    assert body["confidence"] in {"high", "medium", "low"}
    assert isinstance(body["degraded"], bool)


def test_strategy_missing_job_returns_404():
    r = client.post(
        "/api/jobs/does-not-exist/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 404
    assert r.json()["detail"] == "Job not found"


def test_strategy_without_jd_body_returns_422_code():
    job = _create_job(JD_SINGLE_AI)
    with api_module._jobs._connect() as conn:
        conn.execute(
            "UPDATE library_jobs SET jd_text = '' "
            "WHERE job_id = ? AND tenant_id = ?",
            (job["job_id"], _user_id()),
        )
    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "no_jd_text"
    assert r.json()["detail"]["message"]


def test_strategy_without_master_resume_returns_422_code():
    job = _create_job(JD_SINGLE_AI)
    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "no_master_resume"
    assert r.json()["detail"]["message"]


def test_strategy_llm_failure_degrades_to_200(monkeypatch):
    _create_resume()
    job = _create_job(JD_SINGLE_AI)

    def _raise(*args, **kwargs):
        raise RuntimeError("llm boom")

    monkeypatch.setattr(strategy_module, "call_with_role", _raise)
    monkeypatch.setattr(api_module, "build_config", lambda: _config())
    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["degraded"] is True
    assert body["complexity"] == "single"
    assert body["recommended_project_count"] == 2
    assert body["recommended_master_resume_id"] == ""


def test_strategy_is_read_only_and_tenant_scoped(monkeypatch):
    resume = _create_resume()
    job = _create_job(JD_COMPOSITE)
    api_module._jobs.update_job(
        _user_id(),
        job["job_id"],
        workbench_resume_id=resume["resume_id"],
        status="applied",
    )
    payload = _strategy_payload()
    payload["recommended_master_resume_id"] = resume["resume_id"]
    payload["recommended_master_resume_title"] = resume["title"]
    _install_fake_llm(monkeypatch, payload)
    before = _job_row(job["job_id"])
    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    after = _job_row(job["job_id"])
    assert after["workbench_resume_id"] == before["workbench_resume_id"]
    assert after["status"] == before["status"]
    assert after["alignment_status"] == before["alignment_status"]
    # Cross-tenant: the other tenant cannot even see this job.
    r2 = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_other_headers(),
    )
    assert r2.status_code == 404


def test_strategy_cache_hit_skips_second_llm_call(monkeypatch):
    _create_resume()
    job = _create_job(JD_COMPOSITE)
    calls = _install_fake_llm(monkeypatch, _strategy_payload())
    first = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    second = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.json()["cache_hit"] is False
    assert second.json()["cache_hit"] is True
    assert calls["count"] == 1


def test_strategy_prompt_version_change_invalidates_cache(monkeypatch):
    _create_resume()
    job = _create_job(JD_COMPOSITE)
    calls = _install_fake_llm(monkeypatch, _strategy_payload())
    client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert calls["count"] == 1
    monkeypatch.setattr(strategy_module, "STRATEGY_PROMPT_VERSION", "v2")
    client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert calls["count"] == 2


def test_strategy_empty_recommendation_never_fabricates_projects(monkeypatch):
    # A resume without any project heading: the recommendation stays empty
    # with a readable reason, and no project name is invented.
    resume = api_module._resumes.create_master_resume(
        _user_id(), "无项目简历", "# 李四\n## 技能\nPython、Docker"
    )
    job = _create_job(JD_SINGLE_AI)
    payload = _strategy_payload(
        jd_text=JD_SINGLE_AI,
        complexity="single",
        recommended_project_count=2,
        recommended_master_resume_id=resume["resume_id"],
        recommended_master_resume_title=resume["title"],
        project_coverage=[],
        skill_order_suggestion=["Python", "Docker"],
        rationale="单一 AI 应用方向，2 个项目深写。",
    )
    _install_fake_llm(monkeypatch, payload)
    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 200
    body = r.json()
    assert body["recommended_master_resume_id"] == ""
    assert body["recommended_master_resume_title"] == ""
    assert body["recommended_master_resume_note"]
    assert body["project_coverage"] == []
    assert body["degraded"] is True


def test_strategy_uses_role_node_model_not_global_config(httpx_mock, monkeypatch):
    """The request body uses the resolved role node model, not build_config."""
    resume = _create_resume()
    job = _create_job(JD_SINGLE_AI)
    node = _create_role_node("node-model-xyz")
    monkeypatch.setattr(
        api_module,
        "build_config",
        lambda: _config(model="global-config-model"),
    )
    payload = _single_payload(resume)
    httpx_mock.add_response(json=_chat_response(payload))

    r = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["degraded"] is False
    assert body["complexity"] == "single"
    assert body["recommended_project_count"] == 2
    requests = httpx_mock.get_requests()
    assert len(requests) == 1
    assert json.loads(requests[0].content)["model"] == "node-model-xyz"

    # Same node model -> cache hit, no second provider request.
    r2 = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r2.status_code == 200, r2.text
    assert r2.json()["cache_hit"] is True
    assert len(httpx_mock.get_requests()) == 1

    # Node model change -> cache key changes -> new request with the new model.
    api_module._llm_nodes.update_node(
        _user_id(), node["node_id"], {"model": "node-model-2"}
    )
    httpx_mock.add_response(json=_chat_response(payload))
    r3 = client.post(
        f"/api/jobs/{job['job_id']}/resume-strategy",
        headers=_auth_headers(),
    )
    assert r3.status_code == 200, r3.text
    assert r3.json()["cache_hit"] is False
    assert r3.json()["degraded"] is False
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert json.loads(requests[1].content)["model"] == "node-model-2"


def test_daily_cap_cache_hits_do_not_consume_quota(httpx_mock):
    """cap=3: 1 real LLM call + 3 cache hits -> all 200, calls=1, reserves=0."""
    resume = _create_resume()
    job = _create_job(JD_SINGLE_AI)
    user_id = _user_id()
    api_module._settings_store.update_settings(
        user_id, {"daily_llm_cap": 3}
    )
    _create_role_node("node-model-quota", name="quota-node")
    httpx_mock.add_response(json=_chat_response(_single_payload(resume)))

    register_daily_usage_recorder(record_daily_llm_usage)
    try:
        responses = [
            client.post(
                f"/api/jobs/{job['job_id']}/resume-strategy",
                headers=_auth_headers(),
            )
            for _ in range(4)
        ]
    finally:
        register_daily_usage_recorder(None)

    assert [r.status_code for r in responses] == [200, 200, 200, 200]
    assert responses[0].json()["cache_hit"] is False
    assert all(r.json()["cache_hit"] is True for r in responses[1:])
    assert len(httpx_mock.get_requests()) == 1
    usage = api_module._llm_usage.get_usage(user_id)
    assert usage["calls"] == 1
    assert usage["reserves"] == 0


def test_daily_cap_reservation_released_when_no_node_degrades():
    """No usable node never reaches the LLM -> the held slot is released."""
    _create_resume()
    job = _create_job(JD_SINGLE_AI)
    user_id = _user_id()
    api_module._settings_store.update_settings(
        user_id, {"daily_llm_cap": 1}
    )

    responses = [
        client.post(
            f"/api/jobs/{job['job_id']}/resume-strategy",
            headers=_auth_headers(),
        )
        for _ in range(2)
    ]
    assert [r.status_code for r in responses] == [200, 200]
    assert all(r.json()["degraded"] is True for r in responses)
    usage = api_module._llm_usage.get_usage(user_id)
    assert usage["calls"] == 0
    assert usage["reserves"] == 0


def test_daily_cap_still_blocks_second_uncached_llm_call(httpx_mock):
    """cap=1 upper bound: an uncached second LLM call still gets 429."""
    resume = _create_resume()
    job_one = _create_job(JD_SINGLE_AI)
    job_two = _create_job(JD_SINGLE_AI + " 岗位编号 2")
    user_id = _user_id()
    api_module._settings_store.update_settings(
        user_id, {"daily_llm_cap": 1}
    )
    _create_role_node("node-model-cap", name="cap-node")
    httpx_mock.add_response(json=_chat_response(_single_payload(resume)))

    register_daily_usage_recorder(record_daily_llm_usage)
    try:
        first = client.post(
            f"/api/jobs/{job_one['job_id']}/resume-strategy",
            headers=_auth_headers(),
        )
        # Cache hit still works after the cap is exhausted.
        cached = client.post(
            f"/api/jobs/{job_one['job_id']}/resume-strategy",
            headers=_auth_headers(),
        )
        second = client.post(
            f"/api/jobs/{job_two['job_id']}/resume-strategy",
            headers=_auth_headers(),
        )
    finally:
        register_daily_usage_recorder(None)

    assert first.status_code == 200, first.text
    assert first.json()["cache_hit"] is False
    assert cached.status_code == 200, cached.text
    assert cached.json()["cache_hit"] is True
    assert second.status_code == 429
    assert second.json()["detail"]["code"] == "llm_daily_cap_reached"
    assert len(httpx_mock.get_requests()) == 1
    usage = api_module._llm_usage.get_usage(user_id)
    assert usage["calls"] == 1
    assert usage["reserves"] == 0
