"""RA-STRATEGY-1: JD direction composition and base-draft strategy.

Synthetic fixtures only - no real JD, real resume, or personal project name
appears anywhere in this file (contract boundary).
"""

from __future__ import annotations

from resualign import strategy as strategy_module
from resualign.cache import ContentCache
from resualign.strategy import (
    DIRECTION_VOCABULARY,
    STRATEGY_PROMPT_VERSION,
    _strategy_llm,
    _validate_and_normalize,
    build_resume_strategy,
    degraded_fallback,
    normalize_direction,
    project_titles,
)

# --------------------------------------------------------------------------- #
# synthetic fixtures
# --------------------------------------------------------------------------- #
JD_SINGLE_AI = (
    "职位：AI 应用开发工程师。负责构建对话式 AI Agent，开发多轮对话系统，"
    "集成大模型 API 与知识库检索。要求：精通 Python，熟悉 LangChain。"
)
JD_SINGLE_JAVA = (
    "职位：Java 后端工程师。负责高并发后端服务，使用 Spring Boot、MySQL 与"
    "消息队列，保障系统稳定性。要求：3 年以上 Java 开发经验。"
)
JD_COMPOSITE_AI_BACKEND = (
    "职位：AI 应用与 Java 后端工程师。负责构建对话式 AI Agent 产品，同时负责"
    "高并发 Java 后端服务，使用 Spring Boot 开发，处理海量请求与消息队列。"
)
JD_FULLSTACK_COMPOSITE = (
    "职位：全栈工程师。负责前端 React 界面开发与后端 Node.js 服务，也需要开发"
    "对话式 AI 功能并集成大模型 API。要求：掌握前端与后端技术栈。"
)
JD_WEAK_SECONDARY = (
    "职位：AI 应用开发工程师。负责构建对话式 AI Agent，集成大模型 API。"
    "也需要做一些 Java 后端服务开发。"
)
JD_TEST_DEV_WITH_PYTHON = (
    "职位：测试开发工程师。负责自动化测试框架设计与测试用例编写，"
    "提升质量保障效率。要求：熟悉 Python 与 pytest。"
)

RESUME_A = {
    "resume_id": "res-a",
    "title": "主简历A",
    "content": (
        "# 张三\n"
        "## 项目经历\n"
        "### 智能客服平台\n"
        "- 构建对话式 AI 客服，集成大模型 API\n"
        "- 使用 Python 与 LangChain\n"
        "### 电商后端服务\n"
        "- 使用 Java 与 Spring Boot 开发高并发服务\n"
        "## 技能\n"
        "Python、Java、Spring Boot、Docker"
    ),
}
RESUME_NO_PROJECTS = {
    "resume_id": "res-noproj",
    "title": "主简历B",
    "content": "# 李四\n## 技能\nPython、Docker",
}


def _raw_strategy(**overrides):
    raw = {
        "complexity": "single",
        "direction_composition": [
            {
                "direction": "AI 应用/Agent",
                "weight": "primary",
                "evidence": ["构建对话式 AI Agent", "集成大模型 API"],
            }
        ],
        "recommended_project_count": 2,
        "recommended_master_resume_id": "res-a",
        "recommended_master_resume_title": "主简历A",
        "project_coverage": [
            {
                "project": "智能客服平台",
                "direction": "AI 应用/Agent",
                "reason": "直接对应 AI 应用方向",
            }
        ],
        "intent_line_suggestion": "3 年 AI 应用与对话系统开发经验",
        "skill_order_suggestion": ["Python", "LangChain", "Docker"],
        "rationale": "单一 AI 应用方向，2 个项目深写。",
        "risks": [],
        "confidence": "high",
    }
    raw.update(overrides)
    return raw


class FakeStrategyClient:
    """Minimal fake LLM client for the strategy stage (no network)."""

    model = "test-model"

    def __init__(self, raw, model=None):
        self.raw = raw
        self.calls = 0
        self.requested_models = []
        if model is not None:
            self.model = model

    def chat_structured(self, system, user, schema_model, model=None):
        self.calls += 1
        self.requested_models.append(model)
        return self.raw

    def chat_json(self, system, user, model=None):
        self.calls += 1
        self.requested_models.append(model)
        return self.raw


class FakeRoleNodeStore:
    """Minimal role store exposing the profiler node's model."""

    def __init__(self, model="test-model"):
        self.model = model

    def resolve_node_for_role(self, tenant_id, role):
        return {
            "node_id": f"node-{self.model}",
            "name": "fake-node",
            "provider": "openai",
            "model": self.model,
            "base_url": "https://fake-llm.test/v1",
            "api_key": "fake-key",
        }


# --------------------------------------------------------------------------- #
# 1/2/3/4/5: complexity + project count decisions
# --------------------------------------------------------------------------- #
def test_single_ai_jd_is_single_with_two_projects():
    raw = _raw_strategy()
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
    assert strategy["complexity"] == "single"
    assert strategy["recommended_project_count"] == 2
    assert strategy["direction_composition"][0]["direction"] == "AI 应用/Agent"
    assert strategy["direction_composition"][0]["weight"] == "primary"
    assert strategy["recommended_master_resume_id"] == "res-a"
    assert strategy["project_coverage"][0]["project"] == "智能客服平台"
    assert strategy["degraded"] is False


def test_composite_ai_backend_jd_is_composite_with_three_projects():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=3,
        direction_composition=[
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
        project_coverage=[
            {
                "project": "智能客服平台",
                "direction": "AI 应用/Agent",
                "reason": "对应 AI 应用方向",
            },
            {
                "project": "电商后端服务",
                "direction": "Java 后端",
                "reason": "对应后端方向",
            },
        ],
        rationale="复合方向，3 个项目分别覆盖两个方向。",
    )
    strategy = _validate_and_normalize(raw, JD_COMPOSITE_AI_BACKEND, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 3
    directions = {d["direction"]: d["weight"] for d in strategy["direction_composition"]}
    assert directions["AI 应用/Agent"] == "primary"
    assert directions["Java 后端"] == "secondary"
    assert len(strategy["project_coverage"]) == 2
    assert strategy["rationale"]


def test_composite_may_recommend_two_projects_covering_each_direction():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=2,
        direction_composition=[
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
        project_coverage=[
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
        ],
        rationale="复合方向，2 个项目各覆盖一个方向，聚焦深写。",
    )
    strategy = _validate_and_normalize(raw, JD_COMPOSITE_AI_BACKEND, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 2
    covered = {item["direction"] for item in strategy["project_coverage"]}
    assert {"AI 应用/Agent", "Java 后端"} <= covered
    assert strategy["rationale"]


def test_single_java_jd_is_single_with_two_projects():
    raw = _raw_strategy(
        direction_composition=[
            {
                "direction": "Java 后端",
                "weight": "primary",
                "evidence": ["Java 开发经验", "Spring Boot"],
            }
        ],
        project_coverage=[
            {
                "project": "电商后端服务",
                "direction": "Java 后端",
                "reason": "直接对应后端方向",
            }
        ],
        rationale="单一 Java 后端方向，2 个项目深写。",
    )
    strategy = _validate_and_normalize(raw, JD_SINGLE_JAVA, [RESUME_A])
    assert strategy["complexity"] == "single"
    assert strategy["recommended_project_count"] == 2
    assert strategy["direction_composition"][0]["direction"] == "Java 后端"


def test_fullstack_composite_jd_is_composite():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=3,
        direction_composition=[
            {
                "direction": "前端/全栈",
                "weight": "primary",
                "evidence": ["前端 React 界面开发", "前端与后端技术栈"],
            },
            {
                "direction": "AI 应用/Agent",
                "weight": "secondary",
                "evidence": ["对话式 AI 功能", "集成大模型 API"],
            },
        ],
        project_coverage=[
            {
                "project": "智能客服平台",
                "direction": "AI 应用/Agent",
                "reason": "覆盖 AI 功能",
            }
        ],
        rationale="全栈复合方向，3 个项目组织。",
    )
    strategy = _validate_and_normalize(raw, JD_FULLSTACK_COMPOSITE, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 3


# --------------------------------------------------------------------------- #
# 5: insufficient secondary evidence downgrades to single/low with risks
# --------------------------------------------------------------------------- #
def test_insufficient_secondary_evidence_downgrades_to_single_low():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=3,
        direction_composition=[
            {
                "direction": "AI 应用/Agent",
                "weight": "primary",
                "evidence": ["构建对话式 AI Agent", "集成大模型 API"],
            },
            {
                "direction": "Java 后端",
                "weight": "secondary",
                "evidence": ["Java 后端服务开发"],
            },
        ],
    )
    strategy = _validate_and_normalize(raw, JD_WEAK_SECONDARY, [RESUME_A])
    assert strategy["complexity"] == "single"
    # RA-GENERIC-1: 1-5 are all accepted; 2/3 are suggestions, not hard
    # rejection, so the model's 3 is kept even after the complexity downgrade.
    assert strategy["recommended_project_count"] == 3
    assert strategy["confidence"] == "low"
    assert any("证据不足" in risk for risk in strategy["risks"])
    assert strategy["degraded"] is True


def test_single_with_three_projects_is_kept_as_suggestion():
    raw = _raw_strategy(complexity="single", recommended_project_count=3)
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
    assert strategy["complexity"] == "single"
    assert strategy["recommended_project_count"] == 3
    assert strategy["degraded"] is False


def test_project_counts_one_and_four_are_accepted():
    for count in (1, 4):
        raw = _raw_strategy(complexity="single", recommended_project_count=count)
        strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
        assert strategy["complexity"] == "single"
        assert strategy["recommended_project_count"] == count
        assert strategy["degraded"] is False


def test_out_of_range_project_count_falls_back_conservatively():
    raw = _raw_strategy(complexity="single", recommended_project_count=7)
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
    assert strategy["recommended_project_count"] == 2
    assert strategy["degraded"] is True
    assert any("1–5" in risk for risk in strategy["risks"])


def test_composite_two_projects_missing_direction_coverage_kept_with_risk():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=2,
        direction_composition=[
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
        project_coverage=[
            {
                "project": "智能客服平台",
                "direction": "AI 应用/Agent",
                "reason": "覆盖 AI 应用方向",
            },
            {
                "project": "电商后端服务",
                "direction": "AI 应用/Agent",
                "reason": "仍指向 AI 应用方向，未覆盖 Java 后端",
            },
        ],
        rationale="复合方向，2 个项目各覆盖一个方向，聚焦深写。",
    )
    strategy = _validate_and_normalize(raw, JD_COMPOSITE_AI_BACKEND, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 2
    assert any("项目覆盖" in risk for risk in strategy["risks"])


def test_composite_two_projects_without_rationale_kept_with_risk():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=2,
        direction_composition=[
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
        project_coverage=[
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
        ],
        rationale="",
    )
    strategy = _validate_and_normalize(raw, JD_COMPOSITE_AI_BACKEND, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 2
    assert any("理由" in risk for risk in strategy["risks"])


def test_composite_two_projects_with_generic_rationale_kept_with_risk():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=2,
        direction_composition=[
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
        project_coverage=[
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
        ],
        rationale="根据岗位方向与主简历给出底稿与项目组织建议。",
    )
    strategy = _validate_and_normalize(raw, JD_COMPOSITE_AI_BACKEND, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 2
    assert any("理由" in risk for risk in strategy["risks"])


def test_composite_two_projects_with_dual_coverage_and_rationale_kept():
    raw = _raw_strategy(
        complexity="composite",
        recommended_project_count=2,
        direction_composition=[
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
        project_coverage=[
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
        ],
        rationale="复合方向，2 个项目各覆盖一个方向，聚焦深写。",
    )
    strategy = _validate_and_normalize(raw, JD_COMPOSITE_AI_BACKEND, [RESUME_A])
    assert strategy["complexity"] == "composite"
    assert strategy["recommended_project_count"] == 2
    assert strategy["degraded"] is False


# --------------------------------------------------------------------------- #
# 6: LLM failure / no node degrades without blocking
# --------------------------------------------------------------------------- #
def test_no_node_degrades_with_conservative_defaults(monkeypatch):
    def _raise(*args, **kwargs):
        raise RuntimeError("no nodes")

    monkeypatch.setattr(strategy_module, "call_with_role", _raise)
    strategy = build_resume_strategy(
        "tenant-1",
        JD_SINGLE_AI,
        classification={"job_function": "后端开发"},
        resumes=[RESUME_A],
        node_store=object(),
        cache=ContentCache(db_path=":memory:"),
    )
    assert strategy["degraded"] is True
    assert strategy["complexity"] == "single"
    assert strategy["recommended_project_count"] == 2
    assert strategy["recommended_master_resume_id"] == ""
    assert strategy["confidence"] == "low"


def test_missing_node_store_degrades():
    strategy = degraded_fallback(JD_SINGLE_AI, {}, [RESUME_A], "没有可用模型节点")
    assert strategy["degraded"] is True
    assert strategy["complexity"] == "single"
    assert strategy["recommended_project_count"] == 2
    assert strategy["recommended_master_resume_id"] == ""


# --------------------------------------------------------------------------- #
# 7: empty recommendation with readable reason; no fabricated project names
# --------------------------------------------------------------------------- #
def test_no_project_titles_yields_empty_recommendation_with_reason():
    raw = _raw_strategy(
        recommended_master_resume_id="res-noproj",
        recommended_master_resume_title="主简历B",
        project_coverage=[],
        skill_order_suggestion=["Python", "Docker"],
    )
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_NO_PROJECTS])
    assert strategy["recommended_master_resume_id"] == ""
    assert strategy["recommended_master_resume_title"] == ""
    assert strategy["recommended_master_resume_note"]
    assert strategy["project_coverage"] == []
    assert strategy["degraded"] is True


def test_no_master_resumes_at_all_degrades_with_readable_reason():
    strategy = build_resume_strategy(
        "tenant-1",
        JD_SINGLE_AI,
        resumes=[],
        node_store=None,
    )
    assert strategy["degraded"] is True
    assert strategy["recommended_master_resume_id"] == ""
    assert "主简历" in strategy["recommended_master_resume_note"]
    assert strategy["project_coverage"] == []


# --------------------------------------------------------------------------- #
# 8: skill suggestions only from resume; evidence must be verbatim
# --------------------------------------------------------------------------- #
def test_skill_suggestion_filters_resume_missing_skills():
    raw = _raw_strategy(
        skill_order_suggestion=["Python", "LangChain", "Kubernetes", "Docker"],
        intent_line_suggestion="AI 应用开发经验",
    )
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
    # Kubernetes is not in the resume: dropped; the rest keep resume order.
    assert "Kubernetes" not in strategy["skill_order_suggestion"]
    assert strategy["skill_order_suggestion"] == ["Python", "LangChain", "Docker"]
    assert strategy["degraded"] is True


def test_evidence_not_verbatim_in_jd_is_dropped():
    raw = _raw_strategy(
        direction_composition=[
            {
                "direction": "AI 应用/Agent",
                "weight": "primary",
                "evidence": [
                    "构建对话式 AI Agent",
                    "这条是模型编造的，JD 里没有",
                ],
            }
        ],
    )
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
    evidence = strategy["direction_composition"][0]["evidence"]
    assert "这条是模型编造的，JD 里没有" not in evidence
    assert "构建对话式 AI Agent" in evidence
    assert strategy["degraded"] is True


def test_direction_outside_vocabulary_normalizes_to_other():
    assert normalize_direction("量子计算工程师") == "其他"
    assert normalize_direction("") == "其他"
    assert set(DIRECTION_VOCABULARY) >= {
        "AI 应用/Agent",
        "Java 后端",
        "Python 后端",
        "前端/全栈",
        "测试开发",
        "数据",
        "产品",
        "其他",
    }


# --------------------------------------------------------------------------- #
# RA-GENERIC-1: downgrade classification and shared extendable vocabulary
# --------------------------------------------------------------------------- #
def test_test_development_jd_with_python_is_test_development():
    strategy = degraded_fallback(
        JD_TEST_DEV_WITH_PYTHON, {}, [RESUME_A], "没有可用模型节点"
    )
    assert strategy["direction_composition"][0]["direction"] == "测试开发"
    assert strategy["confidence"] == "low"


def test_jd_title_and_duties_outrank_generic_skill_terms():
    # Title/duties say test development while the skills mention Python:
    # the classifier downgrade must not pick Python backend.
    strategy = degraded_fallback(
        JD_TEST_DEV_WITH_PYTHON,
        {"job_function": "后端"},
        [RESUME_A],
        "没有可用模型节点",
    )
    assert strategy["direction_composition"][0]["direction"] == "测试开发"


def test_tied_directions_stay_explicit_in_degraded_fallback():
    jd = "职位：数据产品工程师。负责数据分析与产品设计。"
    strategy = degraded_fallback(jd, {}, [RESUME_A], "没有可用模型节点")
    directions = [d["direction"] for d in strategy["direction_composition"]]
    assert "数据" in directions
    assert "产品" in directions
    assert strategy["confidence"] == "low"
    assert any("并列候选" in risk for risk in strategy["risks"])


def test_tenant_custom_direction_extends_strategy_vocabulary():
    raw = _raw_strategy(
        direction_composition=[
            {
                "direction": "游戏美术",
                "weight": "primary",
                "evidence": ["构建对话式 AI Agent", "集成大模型 API"],
            }
        ],
    )
    strategy = _validate_and_normalize(
        raw, JD_SINGLE_AI, [RESUME_A], extra_vocabulary=["游戏美术"]
    )
    assert strategy["direction_composition"][0]["direction"] == "游戏美术"
    # Without the tenant vocabulary the same term normalizes to 其他.
    strategy = _validate_and_normalize(raw, JD_SINGLE_AI, [RESUME_A])
    assert strategy["direction_composition"][0]["direction"] == "其他"


# --------------------------------------------------------------------------- #
# 9: cache hit skips the LLM; prompt version change invalidates the cache
# --------------------------------------------------------------------------- #
def test_cache_hit_skips_second_llm_call(monkeypatch):
    clients = []
    calls = {"count": 0}

    def _fake_call_with_role(role, fn, node_store, tenant_id, *, fn_kwargs=None):
        calls["count"] += 1
        node = node_store.resolve_node_for_role(tenant_id, role)
        client = FakeStrategyClient(_raw_strategy(), model=node["model"])
        clients.append(client)
        return fn(client, **(fn_kwargs or {})), {"role": role}

    monkeypatch.setattr(strategy_module, "call_with_role", _fake_call_with_role)
    cache = ContentCache(db_path=":memory:")
    node_store = FakeRoleNodeStore("node-model-a")
    kwargs = {
        "tenant_id": "tenant-1",
        "jd_text": JD_SINGLE_AI,
        "resumes": [RESUME_A],
        "node_store": node_store,
        "cache": cache,
    }
    first = build_resume_strategy(**kwargs)
    second = build_resume_strategy(**kwargs)
    assert calls["count"] == 1
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert first["complexity"] == second["complexity"]
    # The role node's model is used, never an explicit override.
    assert clients[0].requested_models == [None]


def test_prompt_version_change_invalidates_cache(monkeypatch):
    calls = {"count": 0}

    def _fake_call_with_role(role, fn, node_store, tenant_id, *, fn_kwargs=None):
        calls["count"] += 1
        node = node_store.resolve_node_for_role(tenant_id, role)
        client = FakeStrategyClient(_raw_strategy(), model=node["model"])
        return fn(client, **(fn_kwargs or {})), {"role": role}

    monkeypatch.setattr(strategy_module, "call_with_role", _fake_call_with_role)
    cache = ContentCache(db_path=":memory:")
    node_store = FakeRoleNodeStore("node-model-a")
    kwargs = {
        "tenant_id": "tenant-1",
        "jd_text": JD_SINGLE_AI,
        "resumes": [RESUME_A],
        "node_store": node_store,
        "cache": cache,
    }
    build_resume_strategy(**kwargs)
    assert calls["count"] == 1
    # A prompt-version bump changes the cache dimension -> cache miss again.
    monkeypatch.setattr(strategy_module, "STRATEGY_PROMPT_VERSION", "v2")
    build_resume_strategy(**kwargs)
    assert calls["count"] == 2


def test_node_model_change_invalidates_cache(monkeypatch):
    clients = []

    def _fake_call_with_role(role, fn, node_store, tenant_id, *, fn_kwargs=None):
        node = node_store.resolve_node_for_role(tenant_id, role)
        client = FakeStrategyClient(_raw_strategy(), model=node["model"])
        clients.append(client)
        return fn(client, **(fn_kwargs or {})), {"role": role}

    monkeypatch.setattr(strategy_module, "call_with_role", _fake_call_with_role)
    cache = ContentCache(db_path=":memory:")
    node_store = FakeRoleNodeStore("node-model-a")
    kwargs = {
        "tenant_id": "tenant-1",
        "jd_text": JD_SINGLE_AI,
        "resumes": [RESUME_A],
        "node_store": node_store,
        "cache": cache,
    }
    first = build_resume_strategy(**kwargs)
    second = build_resume_strategy(**kwargs)
    assert first["cache_hit"] is False
    assert second["cache_hit"] is True
    assert len(clients) == 1
    # Switching the role node's model changes the cache key -> miss + re-call.
    node_store.model = "node-model-b"
    third = build_resume_strategy(**kwargs)
    assert third["cache_hit"] is False
    assert len(clients) == 2
    assert clients[1].model == "node-model-b"
    assert clients[1].requested_models == [None]


# --------------------------------------------------------------------------- #
# cache / prompt version constants
# --------------------------------------------------------------------------- #
def test_strategy_prompt_version_is_registered():
    assert STRATEGY_PROMPT_VERSION == "v1"


def test_project_titles_only_from_original_headings():
    titles = project_titles(RESUME_A["content"])
    assert "智能客服平台" in titles
    assert "电商后端服务" in titles
    assert "技能" not in titles
    assert project_titles(RESUME_NO_PROJECTS["content"]) == []


def test_llm_path_returns_strategy_via_client():
    client = FakeStrategyClient(_raw_strategy())
    strategy = _strategy_llm(
        client,
        jd_text=JD_SINGLE_AI,
        profile_dict=None,
        classification={},
        resumes=[RESUME_A],
        cache=None,
        tenant="tenant-1",
    )
    assert strategy["complexity"] == "single"
    assert strategy["recommended_master_resume_id"] == "res-a"
    assert strategy["cache_hit"] is False
    assert strategy["prompt_version"] == STRATEGY_PROMPT_VERSION
