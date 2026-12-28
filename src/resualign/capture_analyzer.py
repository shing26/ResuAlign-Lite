"""Parse a captured job page into editable fields with verbatim evidence.

RA-INTAKE-1 keeps capture and parsing separate:

- the bookmarklet only grabs page title / URL / visible text (zero site
  selectors);
- this module turns that raw snapshot into structured fields. It always
  computes a deterministic baseline (regex + section heuristics, zero LLM)
  so a failed or unavailable LLM degrades to manual entry instead of
  blocking the user;
- when an LLM is available it gets exactly one call per distinct raw text,
  cached through the shared ``ContentCache`` using the same
  tenant/model/prompt-version/text-hash key conventions as the JD profiler.

Every non-empty ``evidence`` returned here is verified to be a verbatim
substring of the captured text; unverifiable LLM evidence is dropped and the
field confidence is lowered so the confirmation page highlights it.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Optional

from .prompt_versions import CAPTURE_PARSE as _CAPTURE_PARSE_STAGE
from .prompt_versions import get_prompt_version

CAPTURE_PARSE_PROMPT_VERSION = get_prompt_version(_CAPTURE_PARSE_STAGE)
LOW_CONFIDENCE_THRESHOLD = 0.6

SCALAR_FIELDS = (
    "title",
    "company",
    "location",
    "salary_text",
    "education",
    "graduation",
)
LIST_FIELDS = ("responsibilities", "requirements")

CAPTURE_PARSE_PROMPT = """PROMPT_VERSION: capture_parse/v1

你是招聘页面字段抽取器。输入是浏览器书签捕获的岗位页面可见正文（可能包含页面导航、
页脚等杂音）。请只抽取岗位本身的信息，输出一个 JSON 对象，键名固定为：
title / company / location / salary_text / education / graduation /
responsibilities / requirements

每个标量字段（title、company、location、salary_text、education、graduation）的值格式：
{"value": "...", "confidence": 0.0-1.0, "evidence": "..."}
- value：字段内容；没有依据就给空字符串 ""。
- confidence：0 到 1 的小数，表示你对该字段的依据强度。
- evidence：必须是从输入原文中**逐字复制**的一段短语或一行（不得改写、翻译、
  拼接、加省略号）。没有逐字依据时给 ""。

职责与要求字段（responsibilities、requirements）是数组，每项格式：
{"text": "...", "confidence": 0.0-1.0, "evidence": "..."}
- text：一条职责/要求，最多 8 条，每条 ≤ 120 字符，尽量保留原文措辞。
- evidence：同样必须是输入原文中的逐字片段。

规则：
1. 不得脑补原文没有的信息；找不到就空字符串/空数组/低置信度。
2. 岗位名称 title 是招聘岗位名，不是网站名或公司名。
3. location 提取城市（如"上海"、"北京·朝阳"）；salary_text 保留原文薪资写法
   （如"20-30K·15薪"）。
4. education 提取学历要求（如"本科"、"硕士"）；graduation 提取届别/毕业年份
   信号（如"2026届"、"2027年毕业"、"应届"）。
5. 只输出一个 JSON 对象，无 markdown fence，无解释文字。"""

_TITLE_LABEL_RE = re.compile(
    r"^(?:岗位名称|职位名称|招聘岗位|岗位|职位)\s*[:：]\s*(.{2,80})$"
)
_TITLE_KEYWORDS = (
    "工程师",
    "开发",
    "经理",
    "专员",
    "主管",
    "总监",
    "运营",
    "设计",
    "产品",
    "算法",
    "数据",
    "架构",
    "测试",
    "运维",
    "前端",
    "后端",
    "客户端",
    "嵌入式",
    "研究员",
    "专家",
    "顾问",
    "实习生",
    "分析师",
    "策划",
    "销售",
    "市场",
    "助理",
    "管培",
    "engineer",
    "developer",
    "manager",
    "analyst",
    "designer",
    "intern",
)
_COMPANY_LABEL_RE = re.compile(
    r"(?:公司|企业|招聘单位|用人单位|单位)\s*(?:名称)?\s*[:：]\s*"
    r"([^\n\r，,；;|]{2,60})"
)
_LOCATION_LABEL_RE = re.compile(
    r"(?:工作地点|工作城市|工作地址|办公地点|办公地址|所在城市|工作地|地点|城市)"
    r"\s*[:：]\s*([^\n\r，,；;|]{2,40})"
)
_SALARY_RE = re.compile(
    r"\d+(?:\.\d+)?(?:\s*[kK千万])?"
    r"(?:\s*[-~到至—–]\s*\d+(?:\.\d+)?\s*[kK千万])"
    r"(?:\s*[·•]?\s*\d+\s*薪)?"
    r"|\d+(?:\.\d+)?\s*[kK千万]"
    r"(?:\s*[-~到至—–]\s*\d+(?:\.\d+)?\s*[kK千万])?"
    r"(?:\s*[·•]?\s*\d+\s*薪)?"
)
_EDUCATION_RE = re.compile(
    r"(博士|硕士|研究生|本科|大专|专科|中专|高中|Bachelor|Master|PhD|Doctor)"
)
_GRADUATION_RE = re.compile(
    r"(20\d{2}\s*届|20\d{2}\s*年\s*(?:应届)?\s*毕业|应届生|应届|往届)"
)
_RESPONSIBILITY_HEADINGS = (
    "岗位职责",
    "工作职责",
    "职位描述",
    "工作内容",
    "主要职责",
    "职责描述",
)
_REQUIREMENT_HEADINGS = (
    "任职要求",
    "岗位要求",
    "职位要求",
    "任职资格",
    "任职条件",
    "岗位资格",
    "资格要求",
    "Requirements",
    "Qualifications",
)
_SECTION_STOPS = (
    "任职要求",
    "岗位要求",
    "职位要求",
    "任职资格",
    "任职条件",
    "岗位资格",
    "资格要求",
    "岗位职责",
    "工作职责",
    "职位描述",
    "工作内容",
    "薪资福利",
    "福利待遇",
    "公司介绍",
    "公司简介",
    "关于我们",
    "投递方式",
    "申请方式",
)
_BULLET_PREFIX_RE = re.compile(r"^[\s•·\-*–—\d.、)）]+")


def _clamp_confidence(value: Any, default: float = 0.5) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = default
    return round(max(0.0, min(1.0, number)), 2)


def _field(value: Any = "", confidence: Any = 0.0, evidence: Any = "") -> dict[str, Any]:
    return {
        "value": str(value or "").strip(),
        "confidence": _clamp_confidence(confidence, 0.0),
        "evidence": str(evidence or "").strip(),
    }


def _signal(text: Any = "", confidence: Any = 0.0, evidence: Any = "") -> dict[str, Any]:
    return {
        "text": str(text or "").strip()[:200],
        "confidence": _clamp_confidence(confidence, 0.0),
        "evidence": str(evidence or "").strip(),
    }


def _verbatim(raw: str, candidate: Any) -> str:
    """Return ``candidate`` only when it is a verbatim substring of ``raw``."""
    text = str(candidate or "").strip()
    if not text:
        return ""
    if text in raw:
        return text
    collapsed = re.sub(r"\s+", " ", text).strip()
    if collapsed and collapsed in raw:
        return collapsed
    return ""


def _line_around(raw: str, needle: str) -> tuple[str, str]:
    """Return ``(verbatim_evidence, cleaned_line)`` around ``needle``."""
    if not needle:
        return "", ""
    index = raw.find(needle)
    if index < 0:
        return "", ""
    line_start = raw.rfind("\n", 0, index) + 1
    line_end = raw.find("\n", index + len(needle))
    if line_end < 0:
        line_end = len(raw)
    line = raw[line_start:line_end].strip()
    if len(line) <= 160:
        return line, line
    start = max(0, index - 60)
    end = min(len(raw), index + len(needle) + 60)
    return raw[start:end].strip(), line


def _looks_like_job_title(text: str) -> bool:
    lowered = text.lower()
    return any(keyword in lowered for keyword in _TITLE_KEYWORDS)


def _clean_page_title(page_title: str) -> str:
    value = re.sub(r"\s+", " ", str(page_title or "")).strip()
    if not value:
        return ""
    for separator in (" | ", "｜", " - ", " — ", " – ", " · ", "_"):
        if separator not in value:
            continue
        parts = [part.strip() for part in value.split(separator) if part.strip()]
        for part in parts:
            if _looks_like_job_title(part) and len(part) <= 80:
                return part
        if parts and len(parts[0]) <= 80:
            return parts[0]
    return value[:80]


def _page_title_company(page_title: str, title: str) -> str:
    value = re.sub(r"\s+", " ", str(page_title or "")).strip()
    if not value:
        return ""
    for separator in (" - ", " | ", "｜", " — ", " – "):
        if separator in value:
            parts = [part.strip() for part in value.split(separator) if part.strip()]
            if len(parts) >= 2:
                candidate = parts[-1]
                if (
                    candidate
                    and candidate != title
                    and len(candidate) <= 60
                    and not any(
                        word in candidate.lower()
                        for word in ("招聘", "jobs", "careers", "linkedin", "indeed")
                    )
                ):
                    return candidate
    return ""


def _first_labeled(raw: str, pattern: re.Pattern[str]) -> tuple[str, str]:
    match = pattern.search(raw)
    if not match:
        return "", ""
    value = match.group(1).strip().strip(" 　，,;；|")
    if not value:
        return "", ""
    evidence = value if value in raw else _line_around(raw, value)[0]
    return value, evidence


def _first_regex(raw: str, pattern: re.Pattern[str]) -> tuple[str, str]:
    match = pattern.search(raw)
    if not match:
        return "", ""
    value = match.group(0).strip()
    if not value:
        return "", ""
    evidence = value if value in raw else _line_around(raw, value)[0]
    return value, evidence


def _section_items(
    raw: str,
    headings: tuple[str, ...],
    extra_stops: tuple[str, ...],
) -> list[dict[str, Any]]:
    stops = tuple(dict.fromkeys(extra_stops + _SECTION_STOPS))
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    collecting = False

    def _add(text: str, evidence: str) -> None:
        cleaned = text.strip()
        if len(cleaned) < 4:
            return
        key = re.sub(r"\s+", " ", cleaned).casefold()
        if key in seen:
            return
        seen.add(key)
        if evidence not in raw:
            evidence = _line_around(raw, cleaned[:40])[0]
        items.append(_signal(cleaned[:200], 0.45, evidence))

    for raw_line in raw.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        heading_hit = next((h for h in headings if h in line), None)
        if heading_hit is not None and (
            line.startswith(heading_hit) or heading_hit in line[:16]
        ):
            remainder = line.split(heading_hit, 1)[1].lstrip(" :：").strip()
            if remainder:
                _add(remainder, remainder)
            collecting = True
            continue
        if collecting:
            if line.startswith(stops) or any(
                stop in line[:12] for stop in stops
            ):
                break
            cleaned = _BULLET_PREFIX_RE.sub("", line).strip()
            chunks = (
                [chunk for chunk in re.split(r"[；;]", cleaned) if chunk.strip()]
                if len(cleaned) > 80
                else [cleaned]
            )
            for chunk in chunks:
                chunk = chunk.strip()
                _add(chunk, chunk)
        if len(items) >= 8:
            break
    return items[:8]


def deterministic_capture_parse(
    raw_text: str, page_title: str = ""
) -> dict[str, Any]:
    """Build a zero-LLM baseline with verbatim evidence for every hit."""
    raw = raw_text or ""
    lines = [line.strip() for line in raw.splitlines() if line.strip()]

    title, title_evidence = "", ""
    for line in lines[:30]:
        match = _TITLE_LABEL_RE.match(line)
        if match:
            title = match.group(1).strip()
            title_evidence = title if title in raw else line
            break
    if not title:
        for line in lines[:15]:
            if 2 <= len(line) <= 80 and _looks_like_job_title(line):
                candidate = re.sub(
                    r"^(?:招聘|急聘|诚聘|岗位|职位)\s*[:：]?\s*", "", line
                ).strip()
                if candidate:
                    title = candidate
                    title_evidence = candidate if candidate in raw else line
                    break
    title_confidence = 0.55 if title else 0.0
    if not title and page_title:
        title = _clean_page_title(page_title)
        title_confidence = 0.35 if title else 0.0

    company, company_evidence = _first_labeled(raw, _COMPANY_LABEL_RE)
    company_confidence = 0.55 if company else 0.0
    if not company:
        fallback_company = _page_title_company(page_title, title)
        if fallback_company:
            company, company_confidence, company_evidence = (
                fallback_company,
                0.35,
                "",
            )

    location, location_evidence = _first_labeled(raw, _LOCATION_LABEL_RE)
    salary_text, salary_evidence = _first_regex(raw, _SALARY_RE)
    education, education_evidence = _first_regex(raw, _EDUCATION_RE)
    graduation, graduation_evidence = _first_regex(raw, _GRADUATION_RE)

    return {
        "title": _field(title, title_confidence, title_evidence),
        "company": _field(company, company_confidence, company_evidence),
        "location": _field(location, 0.55 if location else 0.0, location_evidence),
        "salary_text": _field(
            salary_text, 0.55 if salary_text else 0.0, salary_evidence
        ),
        "education": _field(
            education, 0.5 if education else 0.0, education_evidence
        ),
        "graduation": _field(
            graduation, 0.5 if graduation else 0.0, graduation_evidence
        ),
        "responsibilities": _section_items(
            raw, _RESPONSIBILITY_HEADINGS, _REQUIREMENT_HEADINGS
        ),
        "requirements": _section_items(
            raw, _REQUIREMENT_HEADINGS, _RESPONSIBILITY_HEADINGS
        ),
    }


def _as_mapping(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        result = dump()
        return result if isinstance(result, dict) else {}
    return {}


def _merge_scalar(
    raw: str,
    llm_field: Any,
    baseline: dict[str, Any],
) -> dict[str, Any]:
    llm = _as_mapping(llm_field)
    value = str(llm.get("value") or "").strip()
    if not value:
        return baseline
    confidence = _clamp_confidence(llm.get("confidence"), 0.5)
    evidence = _verbatim(raw, llm.get("evidence"))
    if not evidence:
        evidence = _line_around(raw, value)[0]
        confidence = min(confidence, 0.45) if evidence else min(confidence, 0.2)
    if value not in raw:
        confidence = min(confidence, 0.4)
    candidate = _field(value, confidence, evidence)
    baseline_evidence = str(baseline.get("evidence") or "")
    if not candidate["evidence"] and baseline_evidence:
        # A verbatim deterministic hit beats an unverifiable LLM guess.
        return baseline
    return candidate


def _merge_signals(
    raw: str,
    llm_items: Any,
    baseline: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    if not isinstance(llm_items, (list, tuple)):
        return baseline
    merged: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in llm_items:
        if isinstance(item, str):
            text = item.strip()
            confidence = 0.4
            evidence = ""
        else:
            data = _as_mapping(item)
            text = str(data.get("text") or "").strip()
            confidence = _clamp_confidence(data.get("confidence"), 0.5)
            evidence = _verbatim(raw, data.get("evidence"))
        if not text:
            continue
        if not evidence:
            evidence = _line_around(raw, text[:60])[0]
            confidence = (
                min(confidence, 0.45) if evidence else min(confidence, 0.2)
            )
        key = re.sub(r"\s+", " ", text).casefold()
        if key in seen:
            continue
        seen.add(key)
        merged.append(_signal(text[:200], confidence, evidence))
        if len(merged) >= 8:
            break
    return merged or baseline


def merge_llm_parse(
    raw_text: str,
    llm_result: Any,
    baseline: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Merge one LLM parse over the deterministic baseline.

    Evidence is always re-verified against the raw text. Any list or field
    the LLM omitted falls back to the deterministic baseline.
    """
    raw = raw_text or ""
    base = baseline if baseline is not None else deterministic_capture_parse(raw)
    parsed = dict(base)
    result = _as_mapping(llm_result)
    for name in SCALAR_FIELDS:
        parsed[name] = _merge_scalar(raw, result.get(name), base.get(name) or _field())
    for name in LIST_FIELDS:
        parsed[name] = _merge_signals(
            raw, result.get(name), base.get(name) or []
        )
    return parsed


def low_confidence_fields(fields: dict[str, Any]) -> list[str]:
    """Return scalar field names that need the confirmation-page highlight.

    A field is highlighted when its confidence is below the threshold *or*
    it carries no verbatim evidence, matching the confirmation page's
    ``isLowConfidence`` rule so server flags and UI highlights never disagree.
    """
    low: list[str] = []
    for name in SCALAR_FIELDS:
        field = fields.get(name) if isinstance(fields, dict) else None
        confidence = (
            field.get("confidence") if isinstance(field, dict) else None
        )
        evidence = (
            str(field.get("evidence") or "").strip()
            if isinstance(field, dict)
            else ""
        )
        if (
            _clamp_confidence(confidence, 0.0) < LOW_CONFIDENCE_THRESHOLD
            or not evidence
        ):
            low.append(name)
    return low


def analyze_capture(
    raw_text: str,
    *,
    page_title: str = "",
    llm_call: Optional[Callable[[str, str, str], Any]] = None,
    cache: Any = None,
    tenant: str = "default",
    model: str = "default",
    prompt_version: str = CAPTURE_PARSE_PROMPT_VERSION,
) -> dict[str, Any]:
    """Return ``{parsed, llm_status, llm_error, cached}`` for one capture.

    ``llm_call`` is invoked at most once and only on a cache miss; it may
    raise (quota/transport/timeout) and the caller still gets the
    deterministic baseline tagged ``degraded`` so manual entry can proceed.
    """
    baseline = deterministic_capture_parse(raw_text, page_title=page_title)
    if cache is not None:
        cached = cache.get(tenant, model, prompt_version, raw_text)
        if isinstance(cached, dict) and isinstance(cached.get("parsed"), dict):
            return {
                "parsed": cached["parsed"],
                "llm_status": "ok",
                "llm_error": "",
                "cached": True,
            }
    if llm_call is None:
        return {
            "parsed": baseline,
            "llm_status": "skipped",
            "llm_error": "",
            "cached": False,
        }
    try:
        result = llm_call(CAPTURE_PARSE_PROMPT, raw_text, model)
    except Exception as exc:  # noqa: BLE001 - degradation is the contract
        return {
            "parsed": baseline,
            "llm_status": "degraded",
            "llm_error": readable_llm_error(exc),
            "cached": False,
        }
    parsed = merge_llm_parse(raw_text, result, baseline)
    if cache is not None:
        cache.put(
            tenant,
            model,
            prompt_version,
            raw_text,
            {"parsed": parsed},
        )
    return {
        "parsed": parsed,
        "llm_status": "ok",
        "llm_error": "",
        "cached": False,
    }


def readable_llm_error(exc: Exception) -> str:
    """Turn a provider/quota exception into a short user-facing message."""
    detail = getattr(exc, "detail", None)
    if isinstance(detail, dict):
        message = detail.get("message") or detail.get("reason") or ""
        if message:
            return str(message)[:300]
    if isinstance(detail, str) and detail.strip():
        return detail.strip()[:300]
    message = str(exc or "").strip()
    return message[:200] if message else "模型解析失败，请手动填写字段"
