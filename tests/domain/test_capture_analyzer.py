"""RA-INTAKE-1: capture-page parsing, verbatim evidence, cache, degradation."""

from __future__ import annotations

from fastapi import HTTPException

from resualign import capture_analyzer
from resualign.cache import ContentCache

SAMPLE_PAGE_TEXT = """后端开发工程师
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


def _llm_payload() -> dict:
    return {
        "title": {
            "value": "后端开发工程师",
            "confidence": 0.94,
            "evidence": "后端开发工程师",
        },
        "company": {
            "value": "星河云科技",
            "confidence": 0.93,
            "evidence": "公司：星河云科技",
        },
        "location": {
            "value": "上海",
            "confidence": 0.91,
            "evidence": "工作地点：上海",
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
            },
            {
                "text": "优化接口性能与稳定性",
                "confidence": 0.85,
                "evidence": "优化接口性能与稳定性",
            },
        ],
        "requirements": [
            {
                "text": "熟悉 Python 与 FastAPI",
                "confidence": 0.91,
                "evidence": "熟悉 Python 与 FastAPI",
            },
            {
                "text": "本科及以上学历",
                "confidence": 0.86,
                "evidence": "本科及以上学历",
            },
        ],
    }


def _assert_all_evidence_verbatim(parsed: dict, raw: str) -> None:
    for name in capture_analyzer.SCALAR_FIELDS:
        evidence = str(parsed[name].get("evidence") or "")
        if evidence:
            assert evidence in raw, f"{name} evidence is not verbatim: {evidence!r}"
    for name in capture_analyzer.LIST_FIELDS:
        for item in parsed[name]:
            evidence = str(item.get("evidence") or "")
            if evidence:
                assert evidence in raw, (
                    f"{name} evidence is not verbatim: {evidence!r}"
                )


def test_deterministic_parse_extracts_sections_with_verbatim_evidence():
    parsed = capture_analyzer.deterministic_capture_parse(SAMPLE_PAGE_TEXT)

    assert parsed["title"]["value"] == "后端开发工程师"
    assert parsed["company"]["value"] == "星河云科技"
    assert parsed["location"]["value"] == "上海"
    assert parsed["salary_text"]["value"] == "25-35K·15薪"
    assert parsed["education"]["value"] == "本科"
    assert parsed["graduation"]["value"] == "2026届"
    assert any("订单服务" in item["text"] for item in parsed["responsibilities"])
    assert any("Python 与 FastAPI" in item["text"] for item in parsed["requirements"])
    _assert_all_evidence_verbatim(parsed, SAMPLE_PAGE_TEXT)


def test_merge_llm_parse_verifies_evidence_and_flags_low_confidence():
    payload = _llm_payload()
    # Bogus evidence whose value still appears in raw: evidence is replaced by
    # a verbatim line and confidence is capped below the highlight threshold.
    payload["company"] = {
        "value": "星河云科技",
        "confidence": 0.97,
        "evidence": "这句话根本不在原文里",
    }
    # Bogus evidence and a hallucinated value: evidence must be dropped and
    # confidence pinned low enough to highlight on the confirmation page.
    payload["graduation"] = {
        "value": "2030届",
        "confidence": 0.96,
        "evidence": "2030届毕业生",
    }

    parsed = capture_analyzer.merge_llm_parse(SAMPLE_PAGE_TEXT, payload)

    assert parsed["title"]["confidence"] >= 0.6
    assert parsed["title"]["evidence"] == "后端开发工程师"
    assert parsed["company"]["confidence"] < 0.6
    assert parsed["company"]["evidence"] in SAMPLE_PAGE_TEXT
    # Unverifiable LLM graduation falls back to the verbatim deterministic hit.
    assert parsed["graduation"]["value"] == "2026届"
    assert parsed["graduation"]["confidence"] < 0.6
    assert parsed["graduation"]["evidence"] in SAMPLE_PAGE_TEXT
    _assert_all_evidence_verbatim(parsed, SAMPLE_PAGE_TEXT)

    low = capture_analyzer.low_confidence_fields(parsed)
    assert "company" in low
    assert "graduation" in low
    assert "title" not in low
    assert "location" not in low


def test_low_confidence_flags_missing_evidence_even_with_high_confidence():
    fields = {
        "title": {"value": "后端开发工程师", "confidence": 0.99, "evidence": ""},
        "company": {
            "value": "星河云科技",
            "confidence": 0.99,
            "evidence": "星河云科技",
        },
        "location": {"value": "", "confidence": 0.0, "evidence": ""},
        "salary_text": {"value": "25-35K", "confidence": 0.8, "evidence": "25-35K"},
        "education": {"value": "本科", "confidence": 0.8, "evidence": "本科"},
        "graduation": {"value": "2026届", "confidence": 0.8, "evidence": "2026届"},
    }
    low = capture_analyzer.low_confidence_fields(fields)
    assert "title" in low
    assert "location" in low
    assert "company" not in low


def test_analyze_capture_makes_one_call_and_returns_verbatim_fields():
    calls: list[tuple[str, str, str]] = []

    def fake_call(prompt: str, text: str, model: str):
        calls.append((prompt, text, model))
        return _llm_payload()

    result = capture_analyzer.analyze_capture(
        SAMPLE_PAGE_TEXT,
        page_title="后端开发工程师 - 星河云科技",
        llm_call=fake_call,
    )

    assert result["llm_status"] == "ok"
    assert result["llm_error"] == ""
    assert len(calls) == 1
    assert capture_analyzer.CAPTURE_PARSE_PROMPT in calls[0][0]
    assert calls[0][1] == SAMPLE_PAGE_TEXT
    _assert_all_evidence_verbatim(result["parsed"], SAMPLE_PAGE_TEXT)


def test_analyze_capture_cache_reuses_same_raw_text_only():
    cache = ContentCache(":memory:")
    calls: list[str] = []

    def fake_call(prompt: str, text: str, model: str):
        calls.append(text)
        return _llm_payload()

    first = capture_analyzer.analyze_capture(
        SAMPLE_PAGE_TEXT,
        llm_call=fake_call,
        cache=cache,
        tenant="tenant-a",
        model="test-model",
    )
    second = capture_analyzer.analyze_capture(
        SAMPLE_PAGE_TEXT,
        llm_call=fake_call,
        cache=cache,
        tenant="tenant-a",
        model="test-model",
    )

    assert len(calls) == 1
    assert first["llm_status"] == "ok"
    assert first["cached"] is False
    assert second["llm_status"] == "ok"
    assert second["cached"] is True
    assert second["parsed"] == first["parsed"]

    # Different raw text -> new call.
    capture_analyzer.analyze_capture(
        SAMPLE_PAGE_TEXT + "\n补充：可远程办公。",
        llm_call=fake_call,
        cache=cache,
        tenant="tenant-a",
        model="test-model",
    )
    # Different tenant -> no cross-tenant cache reuse.
    capture_analyzer.analyze_capture(
        SAMPLE_PAGE_TEXT,
        llm_call=fake_call,
        cache=cache,
        tenant="tenant-b",
        model="test-model",
    )
    assert len(calls) == 3


def test_analyze_capture_degrades_on_llm_http_error():
    raw = SAMPLE_PAGE_TEXT

    def failing_call(prompt: str, text: str, model: str):
        raise HTTPException(
            status_code=429,
            detail={
                "code": "llm_daily_cap_reached",
                "message": "今日 LLM 调用已达上限，缓存命中的分析仍可使用",
            },
        )

    result = capture_analyzer.analyze_capture(raw, llm_call=failing_call)

    assert result["llm_status"] == "degraded"
    assert "上限" in result["llm_error"]
    assert result["parsed"]["title"]["value"] == "后端开发工程师"
    _assert_all_evidence_verbatim(result["parsed"], raw)


def test_analyze_capture_degrades_on_unexpected_transport_error():
    def failing_call(prompt: str, text: str, model: str):
        raise RuntimeError("connect timeout")

    result = capture_analyzer.analyze_capture(
        SAMPLE_PAGE_TEXT, llm_call=failing_call
    )

    assert result["llm_status"] == "degraded"
    assert "connect timeout" in result["llm_error"]
    assert result["parsed"]["company"]["value"] == "星河云科技"


def test_analyze_capture_without_llm_returns_skipped_baseline():
    result = capture_analyzer.analyze_capture(SAMPLE_PAGE_TEXT)
    assert result["llm_status"] == "skipped"
    assert result["parsed"]["location"]["value"] == "上海"
