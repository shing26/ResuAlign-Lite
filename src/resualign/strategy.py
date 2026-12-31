"""JD direction composition and base-draft strategy suggestion (RA-STRATEGY-1).

A read-only strategy layer ahead of the alignment loop: judge whether the JD
is single-direction or composite, recommend a master resume and a project
count, and explain every direction with JD-verbatim evidence phrases. This
module never writes back: it does not touch ``workbench_resume_id``, does not
trigger alignment, and does not change job status.

Decision rules are written into both the prompt and the validator (double
insurance): default to a single direction; only classify as composite when a
secondary direction has >= 2 independent JD signals or the JD explicitly
requires cross-direction duty; insufficient evidence degrades to ``single``
with ``confidence=low`` and an entry in ``risks``. Project names may only come
from the recommended master's original headings; skill suggestions may only
reorder skills already present in the resume; evidence phrases must be
verbatim in the JD. Anything that fails validation is dropped and the result
is marked ``degraded`` - never silently kept.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable, Sequence

from .engine.llm import _structured_or_json
from .engine.role_router import call_with_role, resolve_config_for_role
from .llm_usage import llm_tenant_context
from .prematch import detect_skills
from .prompt_versions import STRATEGY as _STRATEGY_STAGE
from .prompt_versions import get_prompt_version
from .schema_registry import ResumeStrategySchema

logger = logging.getLogger(__name__)

STRATEGY_PROMPT_VERSION = get_prompt_version(_STRATEGY_STAGE)

# Direction vocabulary v1 (fixed, documented in ADR-0071). Anything outside
# the vocabulary normalises to "其他" - the module never invents new words.
DIRECTION_VOCABULARY: tuple[str, ...] = (
    "AI 应用/Agent",
    "Java 后端",
    "Python 后端",
    "前端/全栈",
    "测试开发",
    "数据",
    "产品",
    "其他",
)

# Optional one-click starting templates for the resume library. Kept next to
# the vocabulary so the version library and the strategy layer read the same
# catalog instead of maintaining two independent lists.
DIRECTION_TEMPLATES: tuple[dict[str, str], ...] = (
    {"key": "ai", "name": "AI 应用开发版", "hint": "面向 AI 应用与 Agent 工程岗位"},
    {"key": "backend", "name": "后端全栈版", "hint": "面向服务端与全栈工程岗位"},
    {"key": "agent", "name": "Agent·RAG 版", "hint": "面向检索增强与智能体岗位"},
    {"key": "java", "name": "Java 版", "hint": "面向 Java 服务端岗位"},
)

# Matching fragments for each vocabulary term (space-insensitive). These are
# only for normalization; the LLM is instructed to emit exact vocabulary terms.
_DIRECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "AI 应用/Agent": ("ai应用", "ai agent", "agent", "人工智能应用"),
    "Java 后端": ("java后端", "java"),
    "Python 后端": ("python后端", "python"),
    "前端/全栈": ("前端/全栈", "前端开发", "全栈开发", "前端", "全栈"),
    "测试开发": ("测试开发", "测试"),
    "数据": ("数据",),
    "产品": ("产品",),
    "其他": ("其他",),
}

_COMPLEXITY_CHOICES = ("single", "composite")
_WEIGHT_CHOICES = ("primary", "secondary")
_PROJECT_COUNT_CHOICES = (1, 2, 3, 4, 5)
_CONFIDENCE_CHOICES = ("high", "medium", "low")
_GENERIC_RATIONALE = "根据岗位方向与主简历给出底稿与项目组织建议。"

# Explicit cross-direction duty phrases: one such phrase in the JD counts as
# composite evidence independent of the per-direction signal count.
_CROSS_DIRECTION_PHRASES = (
    "同时负责",
    "兼顾",
    "跨方向",
    "横跨",
    "端到端负责",
    "both",
)

# Keyword rules for the deterministic degrade path (classification result +
# keyword scan). Title and duty wording outranks generic skill mentions, so a
# test-development JD that also mentions Python is still test development.
_DIRECTION_TERMS: dict[str, tuple[str, ...]] = {
    "AI 应用/Agent": (
        "ai 应用",
        "ai应用",
        "agent",
        "大模型",
        "llm",
        "rag",
        "对话式",
    ),
    "Java 后端": ("java", "spring boot", "spring"),
    "Python 后端": ("python", "django", "flask", "fastapi"),
    "前端/全栈": ("前端", "全栈", "react", "vue", "typescript"),
    "测试开发": (
        "测试开发",
        "自动化测试",
        "测试工程师",
        "软件测试",
        "测试用例",
        "质量保障",
        "qa",
    ),
    "数据": ("数据分析", "数据工程", "数据科学", "数据开发"),
    "产品": ("产品经理", "产品设计", "产品运营"),
}

_RESUME_CONTENT_CAP = 6000
_MAX_RESUMES = 8

# Resume heading-like lines that are generic section names, not project
# titles. A project title must be a real heading that is not one of these.
_TOP_LEVEL_SECTION_RE = re.compile(
    r"^\s*(专业技能|技能|技术栈|工作经历|工作经验|项目经历|项目经验|"
    r"教育背景|教育经历|自我评价|荣誉|证书|"
    r"summary|education|work\s+experience|projects?|skills|"
    r"certifications?|awards?)\s*$",
    re.IGNORECASE,
)
_MARKDOWN_HEADING_RE = re.compile(r"^\s*#{2,6}\s+(.+?)\s*$")
_BOLD_HEADING_RE = re.compile(r"^\s*\*\*(.+?)\*\*\s*$")


# --------------------------------------------------------------------------- #
# small helpers
# --------------------------------------------------------------------------- #
def _space_insensitive(text: str) -> str:
    return re.sub(r"\s+", "", text or "").lower()


def normalize_direction(
    value: str | None, extra_vocabulary: Sequence[str] | None = None
) -> str:
    """Map a raw direction name onto the vocabulary.

    Exact vocabulary match first (space-insensitive, case-insensitive), then
    the fixed alias fragments in vocabulary order; anything else becomes
    "其他". ``extra_vocabulary`` carries tenant-defined direction labels so
    the version library and the strategy layer share one extendable catalog.
    """
    raw = _space_insensitive(str(value or ""))
    if not raw:
        return "其他"
    extras = [str(item).strip() for item in (extra_vocabulary or ()) if str(item).strip()]
    for term in [*extras, *DIRECTION_VOCABULARY]:
        if _space_insensitive(term) == raw:
            return term
    for term in extras:
        if _space_insensitive(term) in raw:
            return term
    for term in DIRECTION_VOCABULARY:
        for alias in _DIRECTION_ALIASES.get(term, ()):
            if alias in raw:
                return term
    return "其他"


def _normalize_weight(value: str | None) -> str:
    normalized = str(value or "").strip().lower()
    return normalized if normalized in _WEIGHT_CHOICES else "secondary"


def _verbatim_evidence(value: Any, jd_text: str, limit: int = 3) -> list[str]:
    """Keep only evidence phrases that appear verbatim in the JD."""
    seen: list[str] = []
    if not isinstance(value, list):
        value = [value]
    for item in value:
        phrase = str(item or "").strip()
        if not phrase:
            continue
        if phrase in jd_text and phrase not in seen:
            seen.append(phrase)
        if len(seen) >= limit:
            break
    return seen


def _resume_skills(content: str) -> list[str]:
    """Canonical vocabulary skills present in the resume (verbatim-backed)."""
    return detect_skills(content or "")


def _resume_has_skill(content: str, skill: str) -> bool:
    return bool(skill and str(skill).strip() in (content or ""))


def _rationale_explains_two_projects(rationale: str) -> bool:
    """Whether the rationale explicitly justifies choosing two projects.

    A composite JD may only recommend two projects when the model says why;
    an empty rationale or the generic fallback sentence does not count.
    """
    text = (rationale or "").strip()
    if not text or text == _GENERIC_RATIONALE:
        return False
    mentions_two = any(token in text for token in ("2", "两", "双"))
    return mentions_two and "项目" in text


def _resolved_role_model(node_store: Any, tenant_id: str) -> str:
    """Return the profiler role node's model for the outer cache dimension.

    Mirrors ``call_with_role``'s role resolution so the cache key follows the
    node model that actually serves the call (never the global
    ``build_config().model``). An unresolvable store misses the outer cache
    and lets the normal call/fallback path decide.
    """
    try:
        resolved = resolve_config_for_role(node_store, tenant_id, "profiler")
    except Exception:  # noqa: BLE001 - cache lookup is best-effort
        return ""
    if not isinstance(resolved, dict):
        return ""
    return str(resolved.get("model") or "").strip()


def project_titles(content: str) -> list[str]:
    """Project/section titles from the master resume's original headings.

    Only heading-like lines (markdown ``##``-level lines or standalone
    ``**bold**`` lines) that are not generic top-level section names count;
    an H1 line is treated as the resume owner's name, not a project title.
    This is the only source a ``project_coverage`` entry may name - the
    module never invents project names.
    """
    titles: list[str] = []
    seen: set[str] = set()
    for line in (content or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        match = _MARKDOWN_HEADING_RE.match(line) or _BOLD_HEADING_RE.match(line)
        if match is None:
            continue
        title = match.group(1).strip()
        if not title or _TOP_LEVEL_SECTION_RE.match(title):
            continue
        if title in seen:
            continue
        seen.add(title)
        titles.append(title)
    return titles


def _cache_content(
    jd_text: str,
    resumes: list[dict[str, Any]],
    extra_vocabulary: Sequence[str] | None = None,
) -> str:
    """Composite cache content: JD body + the master-resume collection.

    Any change to the JD text or to any master resume (title/content) changes
    the digest, which is what makes the cache key carry the "master resume
    collection version" required by the contract. Prompt version and model
    are separate cache dimensions in ``ContentCache``.
    """
    collection = [
        {
            "resume_id": resume.get("resume_id"),
            "title": resume.get("title"),
            "content": resume.get("content"),
        }
        for resume in resumes
    ]
    vocabulary = sorted(
        {str(item).strip() for item in (extra_vocabulary or ()) if str(item).strip()}
    )
    return (
        jd_text
        + "\n<<RESUMES>>\n"
        + json.dumps(collection, ensure_ascii=False, sort_keys=True)
        + "\n<<DIRECTIONS>>\n"
        + json.dumps(vocabulary, ensure_ascii=False)
    )


def _profile_summary(profile_dict: dict[str, Any] | None) -> str:
    profile = profile_dict or {}
    parts: list[str] = []
    for key, label in (
        ("must_have_skills", "硬技能"),
        ("business_scenarios", "业务场景"),
        ("soft_skills", "软技能"),
    ):
        values = profile.get(key) or []
        if values:
            parts.append(f"{label}：{'、'.join(str(v) for v in values)}")
    return "；".join(parts) or "暂无结构化画像"


def _user_message(
    jd_text: str,
    profile_dict: dict[str, Any] | None,
    classification: dict[str, Any] | None,
    resumes: list[dict[str, Any]],
    extra_vocabulary: Sequence[str] | None = None,
) -> str:
    classification = classification or {}
    resume_lines = []
    for resume in resumes[:_MAX_RESUMES]:
        content = (resume.get("content") or "").strip()[:_RESUME_CONTENT_CAP]
        resume_lines.append(
            f"- resume_id: {resume.get('resume_id')}\n"
            f"  标题: {resume.get('title') or ''}\n"
            f"  内容:\n{content}"
        )
    vocabulary = [*DIRECTION_VOCABULARY]
    for item in extra_vocabulary or ():
        name = str(item).strip()
        if name and name not in vocabulary:
            vocabulary.append(name)
    return (
        "## 岗位 JD 原文\n"
        f"{jd_text}\n\n"
        "## 已有 JD 画像（复用，勿重复抽取）\n"
        f"{_profile_summary(profile_dict)}\n\n"
        "## 已有岗位分类（复用）\n"
        f"职能: {classification.get('job_function') or '未知'}；"
        f"级别: {classification.get('seniority') or '未知'}；"
        f"技术标签: {'、'.join(str(t) for t in classification.get('tech_tags') or []) or '无'}\n\n"
        "## 方向词表（基础 + 本租户自定义）\n"
        f"{'、'.join(vocabulary)}\n\n"
        "## 本账号主简历列表（标题与内容，只读）\n"
        + ("\n".join(resume_lines) if resume_lines else "（无主简历）")
    )


# --------------------------------------------------------------------------- #
# validation (second line of defence behind the prompt rules)
# --------------------------------------------------------------------------- #
def _composite_evidence_sufficient(
    directions: list[dict[str, Any]], jd_text: str
) -> bool:
    """Composite requires >=2 directions and >=2 secondary signals or an
    explicit cross-direction duty phrase in the JD."""
    if len(directions) < 2:
        return False
    secondaries = [d for d in directions if d["weight"] == "secondary"]
    if not secondaries:
        return False
    if any(len(d.get("evidence") or []) >= 2 for d in secondaries):
        return True
    lowered = jd_text.lower()
    return any(phrase.lower() in lowered for phrase in _CROSS_DIRECTION_PHRASES)


def _resolve_recommended_master(
    raw_id: Any,
    raw_title: Any,
    resumes: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, bool]:
    """Resolve the LLM's pick against the tenant's resume list.

    Accepts the exact resume_id first, then an exact title match. Returns
    ``(master, ok)`` where ``ok=False`` means the pick did not resolve.
    """
    if not resumes:
        return None, False
    by_id = {str(r.get("resume_id") or ""): r for r in resumes}
    if raw_id:
        master = by_id.get(str(raw_id))
        if master is not None:
            return master, True
    if raw_title:
        for master in resumes:
            if str(master.get("title") or "") == str(raw_title):
                return master, True
    return None, False


def _validate_and_normalize(
    raw: dict[str, Any],
    jd_text: str,
    resumes: list[dict[str, Any]],
    extra_vocabulary: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Apply the fixed decision rules to the LLM output.

    Anything that fails validation is dropped or downgraded and the result is
    marked ``degraded``; invalid entries are never silently kept.
    """
    degraded = False

    # 1. complexity: default single; composite only when evidence suffices.
    complexity = (
        str(raw.get("complexity") or "").strip()
        if str(raw.get("complexity") or "").strip() in _COMPLEXITY_CHOICES
        else "single"
    )

    # 2. direction_composition: vocabulary + verbatim evidence, weights.
    directions: list[dict[str, Any]] = []
    raw_directions = raw.get("direction_composition") or []
    if isinstance(raw_directions, list):
        for item in raw_directions:
            if not isinstance(item, dict):
                degraded = True
                continue
            raw_evidence = item.get("evidence") or []
            if not isinstance(raw_evidence, list):
                raw_evidence = [raw_evidence]
            evidence = _verbatim_evidence(item.get("evidence"), jd_text)
            if len(evidence) < len(raw_evidence):
                degraded = True
            direction = normalize_direction(
                str(item.get("direction") or ""), extra_vocabulary
            )
            if not evidence:
                degraded = True
                continue
            directions.append(
                {
                    "direction": direction,
                    "weight": _normalize_weight(item.get("weight")),
                    "evidence": evidence,
                }
            )
    if not directions:
        # No usable direction at all: fully conservative single/其他.
        directions = [
            {
                "direction": "其他",
                "weight": "primary",
                "evidence": [],
            }
        ]
        degraded = True
    elif all(d["weight"] == "secondary" for d in directions):
        for direction in directions:
            direction["weight"] = "primary"
    elif not any(d["weight"] == "primary" for d in directions):
        directions[0]["weight"] = "primary"

    # 3. project count candidate; the final complexity (after the composite
    #    evidence gate) decides the allowed value in step 9 below.
    try:
        raw_project_count = int(raw.get("recommended_project_count") or 0)
    except (TypeError, ValueError):
        raw_project_count = 0
    project_count = raw_project_count

    # 4. recommended master: resolve against the tenant's resumes; the picked
    #    master must expose project titles or the recommendation is empty.
    master, resolved = _resolve_recommended_master(
        raw.get("recommended_master_resume_id"),
        raw.get("recommended_master_resume_title"),
        resumes,
    )
    if not resolved:
        degraded = True
    master_titles = project_titles(master["content"]) if master else []
    no_project_titles = master is not None and not master_titles
    if no_project_titles:
        # 母版无项目标题：推荐为空并说明，不编造项目名；技能建议一并丢弃。
        degraded = True
        master = None
        master_titles = []

    # 5. project_coverage: names must be original headings of the master.
    coverage: list[dict[str, Any]] = []
    if master is not None and master_titles:
        raw_coverage = raw.get("project_coverage") or []
        if isinstance(raw_coverage, list):
            for item in raw_coverage:
                if not isinstance(item, dict):
                    degraded = True
                    continue
                project = str(item.get("project") or "").strip()
                if not project or project not in master_titles:
                    degraded = True
                    continue
                coverage.append(
                    {
                        "project": project,
                        "direction": normalize_direction(
                            str(item.get("direction") or ""), extra_vocabulary
                        ),
                        "reason": str(item.get("reason") or "").strip(),
                    }
                )
    if master is not None and not master_titles and raw.get("project_coverage"):
        degraded = True

    # 6. skill_order_suggestion: only skills already present in the resume.
    resume_content = master["content"] if master else ""
    suggested: list[str] = []
    raw_skills = raw.get("skill_order_suggestion") or []
    if isinstance(raw_skills, list):
        for skill in raw_skills:
            name = str(skill or "").strip()
            if not name:
                degraded = True
                continue
            if not _resume_has_skill(resume_content, name):
                degraded = True
                continue
            if name not in suggested:
                suggested.append(name)

    # 7. free-text fields.
    rationale = str(raw.get("rationale") or "").strip()
    raw_rationale = rationale
    if not rationale:
        degraded = True
        rationale = _GENERIC_RATIONALE
    risks_raw = raw.get("risks") or []
    risks = [
        str(risk).strip()
        for risk in (risks_raw if isinstance(risks_raw, list) else [])
        if str(risk).strip()
    ]
    confidence = (
        str(raw.get("confidence") or "").strip()
        if str(raw.get("confidence") or "").strip() in _CONFIDENCE_CHOICES
        else "low"
    )
    intent_line = str(raw.get("intent_line_suggestion") or "").strip()
    if not intent_line:
        degraded = True

    # 8. composite evidence gate: insufficient secondary evidence downgrades
    #    to single with low confidence and an explicit risk entry.
    if complexity == "composite" and not _composite_evidence_sufficient(
        directions, jd_text
    ):
        complexity = "single"
        degraded = True
        confidence = "low"
        note = "次方向证据不足（少于 2 条独立 JD 信号），已按单一方向处理。"
        if note not in risks:
            risks.append(note)

    # 9. project count accepts 1-5. 2 and 3 remain suggestions, not hard
    #    rejection: keep the model's 1-5 value and only note when a
    #    composite recommendation of 2 lacks coverage/rationale support.
    if project_count not in _PROJECT_COUNT_CHOICES:
        fallback_count = 2 if complexity == "single" else 3
        note = (
            "推荐项目数须为 1–5，"
            f"已按 {fallback_count} 个项目给出保守建议。"
        )
        project_count = fallback_count
        degraded = True
        if note not in risks:
            risks.append(note)
    elif complexity == "composite" and project_count == 2:
        primary_dirs = {
            d["direction"] for d in directions if d["weight"] == "primary"
        }
        secondary_dirs = {
            d["direction"] for d in directions if d["weight"] == "secondary"
        }
        covered_dirs = {item["direction"] for item in coverage}
        covers_both = bool(covered_dirs & primary_dirs) and bool(
            covered_dirs & secondary_dirs
        )
        explains_two = _rationale_explains_two_projects(raw_rationale)
        if not covers_both or not explains_two:
            missing: list[str] = []
            if not covers_both:
                missing.append("项目覆盖未同时覆盖主方向与次方向")
            if not explains_two:
                missing.append("未在理由中说明为何选双项目")
            note = (
                "复合方向推荐 2 个项目时建议同时覆盖双方向并说明理由（"
                + "；".join(missing)
                + "）；已保留 2 个项目建议，供人工确认。"
            )
            if note not in risks:
                risks.append(note)

    # Recommended-master explanation when empty.
    if no_project_titles:
        note = "所选主简历没有可识别的项目标题，暂不自动推荐底稿，避免编造项目名。"
    elif master is None:
        note = "没有合适的主简历：建议先在「简历中心」创建或完善主简历后再查看策略。"
    else:
        note = ""

    return {
        "complexity": complexity,
        "direction_composition": directions,
        "recommended_project_count": project_count,
        "recommended_master_resume_id": master["resume_id"] if master else "",
        "recommended_master_resume_title": master["title"] if master else "",
        "recommended_master_resume_note": note,
        "project_coverage": coverage,
        "intent_line_suggestion": intent_line,
        "skill_order_suggestion": suggested,
        "rationale": rationale,
        "risks": risks,
        "confidence": confidence,
        "degraded": degraded,
    }


# --------------------------------------------------------------------------- #
# LLM path and deterministic degrade
# --------------------------------------------------------------------------- #
def _jd_title(jd_text: str) -> str:
    """Return the JD's title line (common Chinese/English prefixes first)."""
    lines = [line.strip() for line in (jd_text or "").splitlines() if line.strip()]
    for line in lines[:4]:
        match = re.match(
            r"^(?:职位|岗位|职位名称|岗位名称|title|job\s*title)\s*[:：]\s*(.+)$",
            line,
            re.IGNORECASE,
        )
        if match:
            return match.group(1)
    return lines[0] if lines else ""


def _jd_duties(jd_text: str) -> str:
    """Sentences/lines that describe duties, which outrank skill lists."""
    picked: list[str] = []
    for line in (jd_text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(
            keyword in stripped
            for keyword in ("负责", "职责", "工作内容", "日常工作", "参与", "负责")
        ):
            picked.append(stripped)
    return "\n".join(picked)


def _direction_scores(jd_text: str) -> dict[str, int]:
    title = _jd_title(jd_text)
    duties = _jd_duties(jd_text)
    full = jd_text or ""
    title_lower = title.lower()
    duties_lower = duties.lower()
    full_lower = full.lower()
    scores: dict[str, int] = {}
    for direction, terms in _DIRECTION_TERMS.items():
        score = 0
        for term in terms:
            needle = term.lower()
            if needle in title_lower:
                score += 3
            if needle in duties_lower:
                score += 2
            if needle in full_lower:
                score += 1
        if score:
            scores[direction] = score
    return scores


def _direction_evidence(jd_text: str, direction: str) -> list[str]:
    lowered = (jd_text or "").lower()
    for term in _DIRECTION_TERMS.get(direction, ()):
        index = lowered.find(term.lower())
        if index >= 0:
            phrase = jd_text[index : index + len(term)]
            if phrase.strip():
                return [phrase]
    return []


def _keyword_directions(
    jd_text: str,
    classification: dict[str, Any] | None,
    extra_vocabulary: Sequence[str] | None = None,
) -> tuple[list[tuple[str, list[str]]], bool]:
    """Score title/duties above skill mentions; ties stay explicit.

    Returns ``(candidates, tied)`` where each candidate is
    ``(direction, evidence)``. ``tied=True`` means the deterministic signal is
    insufficient or top candidates share the same score, so the fallback must
    surface every tied candidate with low confidence instead of guessing.
    """
    scores = _direction_scores(jd_text)
    job_function = str((classification or {}).get("job_function") or "")
    if job_function:
        direction = normalize_direction(job_function, extra_vocabulary)
        if direction != "其他":
            scores[direction] = scores.get(direction, 0) + 1
    if not scores:
        return [("其他", [])], True
    top_score = max(scores.values())
    top = [name for name, score in scores.items() if score == top_score]
    tied = len(top) > 1 or top_score <= 1
    if tied:
        # Keep only the strongest tied candidates; a weak single hit still
        # stays low-confidence with its explicit risk note.
        top = sorted(top, key=lambda name: (-scores[name], name))
    return [(name, _direction_evidence(jd_text, name)) for name in top], tied


def degraded_fallback(
    jd_text: str,
    classification: dict[str, Any] | None,
    resumes: list[dict[str, Any]],
    reason: str,
    extra_vocabulary: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Conservative advice when the LLM cannot be used (never blocks).

    Defaults per contract: single direction, 2 projects, recommended master
    empty, ``degraded=true``. The direction comes from the classification
    result plus a keyword scan of the JD.
    """
    candidates, tied = _keyword_directions(
        jd_text, classification, extra_vocabulary
    )
    directions = [
        {
            "direction": direction,
            "weight": "primary" if index == 0 else "secondary",
            "evidence": evidence,
        }
        for index, (direction, evidence) in enumerate(candidates)
    ]
    risks = [reason or "模型暂不可用，建议人工核对方向判断与底稿选择。"]
    if tied:
        labels = "、".join(direction for direction, _ in candidates)
        if len(candidates) > 1:
            risks.append(
                f"方向证据不足，并列候选：{labels}；请人工确认方向与底稿。"
            )
        else:
            risks.append(
                f"方向证据不足（{labels}），仅作低置信度参考；请人工确认方向与底稿。"
            )
    return {
        "complexity": "single",
        "direction_composition": directions,
        "recommended_project_count": 2,
        "recommended_master_resume_id": "",
        "recommended_master_resume_title": "",
        "recommended_master_resume_note": (
            "降级建议：模型暂不可用，未自动推荐底稿；请手动选择主简历后运行对齐。"
        ),
        "project_coverage": [],
        "intent_line_suggestion": "",
        "skill_order_suggestion": [],
        "rationale": "模型暂不可用，按保守规则给出建议：单一方向、2 个项目深写。",
        "risks": risks,
        "confidence": "low",
        "degraded": True,
    }


def _strategy_llm(
    client: Any,
    *,
    jd_text: str,
    profile_dict: dict[str, Any] | None,
    classification: dict[str, Any] | None,
    resumes: list[dict[str, Any]],
    cache: Any,
    tenant: str,
    extra_vocabulary: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Run the strategy LLM call (role-routed) with cache read/write.

    The model is always the role node's model: both the request body (via
    ``client.model``) and the cache dimension use it, never a global config
    override.
    """
    resolved_model = str(getattr(client, "model", "") or "default")
    cache_key = _cache_content(jd_text, resumes, extra_vocabulary)
    if cache is not None:
        cached = cache.get(tenant, resolved_model, STRATEGY_PROMPT_VERSION, cache_key)
        if cached is not None:
            cached = dict(cached)
            cached["cache_hit"] = True
            return cached
    raw = _structured_or_json(
        client,
        STRATEGY_PROMPT,
        _user_message(
            jd_text, profile_dict, classification, resumes, extra_vocabulary
        ),
        ResumeStrategySchema,
    )
    strategy = _validate_and_normalize(
        raw, jd_text, resumes, extra_vocabulary
    )
    strategy["prompt_version"] = STRATEGY_PROMPT_VERSION
    strategy["cache_hit"] = False
    if cache is not None:
        cache.put(tenant, resolved_model, STRATEGY_PROMPT_VERSION, cache_key, strategy)
    return strategy


def build_resume_strategy(
    tenant_id: str,
    jd_text: str,
    profile_dict: dict[str, Any] | None = None,
    classification: dict[str, Any] | None = None,
    resumes: list[dict[str, Any]] | None = None,
    node_store: Any = None,
    cache: Any = None,
    reserve_quota: Callable[[], None] | None = None,
    extra_vocabulary: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Produce a resume strategy for one job (read-only).

    At most one LLM call: a cache hit (JD + master-resume collection + prompt
    version + resolved role-node model) returns immediately with
    ``cache_hit=true``. The optional ``reserve_quota`` callback runs only
    after that cache lookup misses, right before the LLM attempt, so cache
    hits never consume a daily-cap slot. LLM failure/timeout/no-node degrades
    to ``degraded_fallback`` instead of raising, so manual base-draft
    selection and alignment are never blocked. Degraded results are not
    cached (a transient failure must not poison the cache and block a later
    good run).
    """
    jd_text = (jd_text or "").strip()
    resumes = [r for r in (resumes or []) if r and (r.get("content") or "").strip()]
    classification = classification or {}
    if not jd_text or not resumes:
        reason = "缺少 JD 正文" if not jd_text else "本账号还没有主简历"
        return degraded_fallback(
            jd_text, classification, resumes, reason, extra_vocabulary
        )
    if node_store is None:
        return degraded_fallback(
            jd_text,
            classification,
            resumes,
            "没有可用的模型节点",
            extra_vocabulary,
        )

    resolved_model = _resolved_role_model(node_store, tenant_id)
    cache_key = _cache_content(jd_text, resumes, extra_vocabulary)
    if cache is not None and resolved_model:
        cached = cache.get(
            tenant_id, resolved_model, STRATEGY_PROMPT_VERSION, cache_key
        )
        if cached is not None:
            cached = dict(cached)
            cached["cache_hit"] = True
            return cached

    if reserve_quota is not None:
        reserve_quota()

    try:
        with llm_tenant_context(tenant_id):
            result, _meta = call_with_role(
                "profiler",
                _strategy_llm,
                node_store,
                tenant_id,
                fn_kwargs={
                    "jd_text": jd_text,
                    "profile_dict": profile_dict,
                    "classification": classification,
                    "resumes": resumes,
                    "cache": cache,
                    "tenant": tenant_id,
                    "extra_vocabulary": extra_vocabulary,
                },
            )
        return result
    except Exception as exc:  # noqa: BLE001 - degrade, never block
        logger.warning("resume strategy LLM failed for %s: %s", tenant_id, exc)
        return degraded_fallback(
            jd_text,
            classification,
            resumes,
            "模型调用失败，已降级为保守建议",
            extra_vocabulary,
        )


STRATEGY_PROMPT = """PROMPT_VERSION: strategy/v1

你是一名简历策略分析师。基于岗位 JD、已有 JD 画像与分类、本账号的主简历列表，给出底稿选择与项目组织策略。

## 输出契约（只能输出一个 JSON 对象，字段固定，不得增减）
键名固定：complexity / direction_composition / recommended_project_count / recommended_master_resume_id / recommended_master_resume_title / project_coverage / intent_line_suggestion / skill_order_suggestion / rationale / risks / confidence

- complexity：只能是 "single"（单一方向）或 "composite"（复合方向）
- direction_composition：数组，每项 {direction, weight, evidence}；direction 必须逐字取自方向词表；weight 只能是 "primary"/"secondary"；evidence 为 JD 原文逐字短语 1-3 条，必须能在 JD 原文中找到，不得改写、不得翻译
- recommended_project_count：1–5 的整数；2（单一方向深写）与 3（复合方向组织）只是建议，不是硬性要求
- recommended_master_resume_id：输入中某份主简历的 resume_id 逐字；没有合适母版时为 null
- recommended_master_resume_title：所选主简历的标题逐字
- project_coverage：数组，每项 {project, direction, reason}；project 必须逐字取自所选母版原文中的项目/章节标题，不得编造；direction 来自方向词表；reason 一句话理由
- intent_line_suggestion：意向行建议，只使用 JD 与简历已有事实支撑的说法
- skill_order_suggestion：数组，只能重排简历原文已有的技能，禁止新增
- rationale：一句话总理由（复合且推荐 2 个项目时必须说明为什么双项目能覆盖各方向）
- risks：数组，覆盖缺口或不确定项
- confidence：只能是 "high"/"medium"/"low"

## 方向词表（基础词表 + 输入中的本租户自定义方向；词表外归「其他」，不得自造新词）
AI 应用/Agent、Java 后端、Python 后端、前端/全栈、测试开发、数据、产品、其他

## 判定规则（写死，不得自由发挥）
1. 默认偏单一方向；判复合必须有证据：次方向至少 2 条独立的 JD 信号，或 JD 明确要求跨方向职责；证据不足判单一且 confidence=low 并在 risks 说明。
2. 单一方向通常建议 2 个项目深写；复合方向通常建议 3 个项目，或 2 个项目各覆盖一个方向（rationale 建议说明为什么）。项目数可在 1–5 内按实际调整，不强行校正。
4. 项目名只能来自母版原文标题；技能只能来自简历已有技能；evidence 必须 JD 原文逐字可查。

## 提交前自检
- 11 个字段齐全、类型正确；方向均来自词表；evidence 均能在 JD 原文逐字找到；项目名均来自所选母版原文标题；技能建议均来自简历已有技能；
- 只输出一个 JSON 对象，无 markdown fence，无解释文字。"""
