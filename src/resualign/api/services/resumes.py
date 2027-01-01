
import hashlib
import logging
import re
import uuid
from typing import Any, Optional

from pydantic import BaseModel, Field

from ...app.context import context
from ...prompt_versions import RESUME_PROFILE as _RESUME_PROFILE_STAGE
from ...prompt_versions import get_prompt_version
from ...resume_optimize import (
    _BOUNDARY_HEADING_LINE_RE,
    _SECTION_HEADING_LINE_RE,
    extract_project_modules,
)
from ...strategy import _DIRECTION_TERMS
from ...workspace import ResumeLibraryError

logger = logging.getLogger(__name__)


def _content_sha256(text: str) -> str:
    """Return a stable content fingerprint for the diagnosis cache."""
    return hashlib.sha256((text or '').encode('utf-8')).hexdigest()

def _cached_diagnosis(resume: dict[str, Any], config: Any, tenant_id: str) -> Optional[dict[str, Any]]:
    """Reuse a previous diagnosis when resume content and model match."""
    latest_job_id = resume.get('latest_diagnosis_job_id')
    diag: Optional[dict[str, Any]] = None
    if latest_job_id:
        snapshot = context._registry.snapshot(
            latest_job_id, tenant_id=tenant_id
        )
        if snapshot is not None and snapshot.get('status') == 'succeeded':
            result = snapshot.get('result') or {}
            if result.get('diagnosis_source_hash') == context._content_sha256(
                resume.get('content') or ''
            ):
                diag = result.get('diagnosis') or {}
    if not diag and resume.get('resume_id'):
        persisted = context._resumes.get_latest_diagnosis_snapshot(
            tenant_id, resume['resume_id']
        )
        if persisted is not None:
            stored_diag, source_hash = persisted
            if source_hash == context._content_sha256(
                resume.get('content') or ''
            ):
                diag = stored_diag
    if not diag:
        return None
    # Module 4: dual-key guard — content hash (checked per snapshot above),
    # prompt version, and model. A diagnosis computed with an older
    # DIAG_PROMPT_VERSION is stale even when the resume content is
    # unchanged; reusing it would align against outdated skills.
    from ...engine.llm import DIAG_PROMPT_VERSION
    diag_version = diag.get('prompt_version') or ''
    if diag_version and diag_version != DIAG_PROMPT_VERSION:
        return None
    if diag.get('model') != config.model:
        return None
    return {'score': diag.get('score', 0), 'skills': diag.get('skills') or [], 'issues': diag.get('issues') or []}


def backfill_diagnosis_snapshots() -> int:
    """Persist currently-valid registry diagnosis results into master resumes."""
    written = 0
    for ref in context._resumes.list_resume_diagnosis_refs():
        if ref['has_snapshot']:
            continue
        snapshot = context._registry.snapshot(
            ref['latest_diagnosis_job_id'],
            tenant_id=ref['tenant_id'],
        )
        if snapshot is None or snapshot.get('status') != 'succeeded':
            continue
        result = snapshot.get('result') or {}
        source_hash = result.get('diagnosis_source_hash') or ''
        if source_hash != _content_sha256(ref['content']):
            continue
        diagnosis = result.get('diagnosis') or {}
        if not diagnosis:
            continue
        updated = context._resumes.set_latest_diagnosis_snapshot(
            ref['tenant_id'],
            ref['resume_id'],
            diagnosis,
            source_hash,
        )
        if updated is not None:
            written += 1
    if written:
        logger.info('Backfilled %s persisted resume diagnosis snapshots', written)
    return written



# ---------------------------------------------------------------------------
# 结构化档案抽取（网申回填数据源，#61 预研方案 A）
# ---------------------------------------------------------------------------

PROFILE_PROMPT_VERSION = get_prompt_version(_RESUME_PROFILE_STAGE)


class ResumeProfileOut(BaseModel):
    """chat_structured 的目标形状（与 ResumeProfileData 对齐）。"""

    basic: dict[str, Any] = Field(default_factory=dict)
    education: list[dict[str, Any]] = Field(default_factory=list)
    work: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    summary: str = ""

_PROFILE_SYSTEM = (
    "你是简历结构化引擎。从主简历 Markdown 中抽取原子字段供网申表单自动填充。"
    "只抽取简历中明确存在的事实，缺失字段留空字符串或空数组，绝不编造。"
    "日期统一为 YYYY-MM 或 YYYY 格式（以简历原文为准）。"
    "联系方式可能写在同一行并用 ｜ / | / 空格分隔（如「电话 138-xxxx ｜ 邮箱 xx@yy.com」），"
    "逐项拆出填入 basic 对应字段。工作经历可能以「项目经历」「实习经历」段落呈现——"
    "有受雇公司属性的条目归 work，其余归 projects。"
)


class _ProfileSchema(BaseModel):
    """LLM structured output 的目标形状（与 ResumeProfileData 对齐）。"""

    basic: dict[str, Any] = Field(default_factory=dict)
    education: list[dict[str, Any]] = Field(default_factory=list)
    work: list[dict[str, Any]] = Field(default_factory=list)
    projects: list[dict[str, Any]] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    summary: str = ""


def extract_resume_profile(user: dict[str, Any], resume_id: str) -> dict[str, Any]:
    """Extract (and persist) the structured profile for one master resume."""
    tenant_id = user["user_id"]
    resume = context._resumes.get_master_resume(tenant_id, resume_id)
    if resume is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Master resume not found")
    content = resume.get("content") or ""
    if not content.strip():
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail="主简历内容为空，无法抽取")

    config = context.build_config()
    if not config.is_llm_configured:
        from fastapi import HTTPException

        raise HTTPException(
            status_code=503,
            detail="LLM 未配置。结构化抽取需要模型，请先在设置页配置节点。",
        )

    from ...engine.llm import OpenAIClient

    client = OpenAIClient(config, timeout=45.0, max_tokens=2048)
    try:
        result = client.chat_structured(
            _PROFILE_SYSTEM,
            content[:12000],
            ResumeProfileOut,
        )
    finally:
        client.close()

    profile = {
        "basic": {
            "name": str((result.get("basic") or {}).get("name", "")),
            "phone": str((result.get("basic") or {}).get("phone", "")),
            "email": str((result.get("basic") or {}).get("email", "")),
            "gender": str((result.get("basic") or {}).get("gender", "")),
            "birth": str((result.get("basic") or {}).get("birth", "")),
            "location": str((result.get("basic") or {}).get("location", "")),
            "id_number": "",
        },
        "education": result.get("education") or [],
        "work": result.get("work") or [],
        "projects": result.get("projects") or [],
        "skills": result.get("skills") or [],
        "summary": str(result.get("summary", "")),
    }
    # 证件号绝不自动抽取（敏感字段，用户在编辑 UI 自行补充）。
    # 缺陷 #2 兜底：LLM 漏抽联系方式时用规则从原文填充空位（LLM 值优先）。
    from ...local_fallback import enrich_profile_from_text

    profile = enrich_profile_from_text(content, profile)
    saved = context._resumes.save_resume_profile(
        tenant_id,
        resume_id,
        profile,
        _content_sha256(content),
        config.model,
    )
    if saved is None:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail="Master resume not found")
    return {"profile": saved["profile"], "extracted_with": config.model}


# ---------------------------------------------------------------------------
# Resume library (RA-RESUME-LIB-1)
# ---------------------------------------------------------------------------


def _resume_sha256(content: str) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def _display_project_title(raw_title: str) -> str:
    """Strip Markdown heading/bullet markers from a parsed entry title."""
    cleaned = re.sub(r"^\s*#{1,6}\s*", "", raw_title or "")
    cleaned = re.sub(r"^\s*[-*•▪●○◦·∙‣◦◆◇■□★☆※]\s*", "", cleaned)
    return cleaned.strip()[:60]


def _project_preview(original: str) -> str:
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", original or "")
    return re.sub(r"\s+", " ", text).strip()[:160]


def _project_records(content: str) -> list[dict[str, Any]]:
    """Return deterministic, content-addressed project entries.

    Keys derive only from source text, never from an LLM. Changing a selected
    entry changes its key, so sync fails closed (``needs_review``) instead of
    silently selecting a similarly titled entry.
    """
    records: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for module in extract_project_modules(content):
        section = str(module.get("module") or "")
        index = int(module.get("index") or 0)
        original = str(module.get("original") or "")
        digest = hashlib.sha256(
            f"{section}\0{original}".encode("utf-8")
        ).hexdigest()[:16]
        count = seen.get(digest, 0) + 1
        seen[digest] = count
        key = digest if count == 1 else f"{digest}-{count}"
        title = (
            _display_project_title(str(module.get("title") or ""))
            or f"{section} 第{index + 1}条"
        )
        records.append(
            {
                "project_key": key,
                "title": title,
                "section": section,
                "preview": _project_preview(original),
                "original": original,
            }
        )
    return records


def inspect_resume_projects(content: str) -> dict[str, Any]:
    """Deterministic project-list projection used by the library UI/API."""
    records = _project_records(content)
    projects = [
        {
            "project_key": item["project_key"],
            "title": item["title"],
            "section": item["section"],
            "preview": item["preview"],
        }
        for item in records
    ]
    return {
        "projects": projects,
        "reason": None if projects else "projects_unparsed",
    }


def _normalize_project_selection(
    selected_projects: list[Any] | None,
    *,
    max_projects: int | None = 3,
) -> list[dict[str, str]]:
    if selected_projects is None:
        return []
    if max_projects is not None and len(selected_projects) > max_projects:
        raise ResumeLibraryError(
            "invalid_project_selection",
            "At most three projects may be selected",
            status_code=422,
        )
    result: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in selected_projects:
        if isinstance(raw, str):
            key, title, section = raw.strip(), "", ""
        elif isinstance(raw, dict):
            key = str(raw.get("project_key") or raw.get("key") or "").strip()
            title = str(raw.get("title") or "")
            section = str(raw.get("section") or "")
        else:
            key, title, section = "", "", ""
        if not key or len(key) > 80 or key in seen:
            raise ResumeLibraryError(
                "invalid_project_selection",
                "Each selected project needs a unique project_key",
                status_code=422,
            )
        seen.add(key)
        result.append(
            {
                "project_key": key,
                "title": title,
                "section": section,
            }
        )
    return result


def _normalize_project_rules(
    project_rules: list[Any] | None,
) -> list[dict[str, str]]:
    if project_rules is None:
        return []
    if len(project_rules) > 3:
        raise ResumeLibraryError(
            "invalid_rules",
            "At most three project rules may be saved",
            status_code=422,
        )
    result: list[dict[str, str]] = []
    for raw in project_rules:
        if isinstance(raw, str):
            text = raw
            project_key = ""
            rule_id = ""
        elif isinstance(raw, dict):
            text = str(raw.get("text") or "")
            project_key = str(raw.get("project_key") or "").strip()
            rule_id = str(raw.get("rule_id") or "").strip()
        else:
            text, project_key, rule_id = "", "", ""
        cleaned = text.strip()
        if not cleaned or len(cleaned) > 500:
            raise ResumeLibraryError(
                "invalid_rules",
                "Each project rule must contain 1–500 characters",
                status_code=422,
            )
        result.append(
            {
                "rule_id": rule_id[:80] or uuid.uuid4().hex[:12],
                "text": cleaned,
                "project_key": project_key[:80],
            }
        )
    return result


def _normalize_strategy_presets(
    strategy_presets: dict[str, Any] | None,
) -> dict[str, bool]:
    """Keep only the four known preset keys; every value must be a boolean.

    Missing keys are intentionally dropped here and default to enabled on
    read (the store projection fills them with ``True``).
    """
    if strategy_presets is None:
        return {}
    if not isinstance(strategy_presets, dict):
        raise ResumeLibraryError(
            "invalid_strategy_presets",
            "Strategy presets must be an object",
            status_code=422,
        )
    known = {
        "max_three_projects",
        "dual_three_project",
        "reorder_keeps_content",
        "order_is_narrative",
    }
    normalized: dict[str, bool] = {}
    for key, value in strategy_presets.items():
        if key not in known:
            continue
        if not isinstance(value, bool):
            raise ResumeLibraryError(
                "invalid_strategy_presets",
                f"Strategy preset {key} must be a boolean",
                status_code=422,
            )
        normalized[key] = value
    return normalized


_STRATEGY_PRESET_DEFAULTS: dict[str, bool] = {
    "max_three_projects": True,
    "dual_three_project": True,
    "reorder_keeps_content": True,
    "order_is_narrative": True,
}


def _effective_strategy_presets(
    presets: dict[str, Any] | None,
) -> dict[str, bool]:
    effective = dict(_STRATEGY_PRESET_DEFAULTS)
    if isinstance(presets, dict):
        for key in effective:
            value = presets.get(key)
            if isinstance(value, bool):
                effective[key] = value
    return effective


def _enforce_strategy_preset_selection(
    selection: list[dict[str, Any]],
    presets: dict[str, Any] | None,
) -> None:
    """Apply the per-variant strategy presets to a project selection.

    ``max_three_projects`` caps the total number of selected projects.
    ``dual_three_project`` governs selections that span more than one project
    section: at most two sections, at most three projects from each. A
    single-section selection stays under ``max_three_projects`` only.
    """
    effective = _effective_strategy_presets(presets)
    total = len(selection)
    if effective["max_three_projects"] and total > 3:
        raise ResumeLibraryError(
            "invalid_project_selection",
            "At most three projects may be selected",
            status_code=422,
        )
    if not effective["dual_three_project"]:
        return
    section_counts: dict[str, int] = {}
    for item in selection:
        section = str(item.get("section") or "").strip()
        section_counts[section] = section_counts.get(section, 0) + 1
    if len(section_counts) <= 1:
        return
    if len(section_counts) > 2:
        raise ResumeLibraryError(
            "invalid_project_selection",
            "At most two project sections may be selected under the dual three-project strategy",
            status_code=422,
        )
    if any(count > 3 for count in section_counts.values()):
        raise ResumeLibraryError(
            "invalid_project_selection",
            "At most three projects per section may be selected under the dual three-project strategy",
            status_code=422,
        )


def _validate_sync_mode(value: Any) -> str:
    mode = str(value or "auto")
    if mode not in ("auto", "manual", "paused"):
        raise ResumeLibraryError(
            "invalid_sync_mode",
            "sync_mode must be auto, manual, or paused",
            status_code=422,
        )
    return mode


def _section_blocks(
    lines: list[str],
) -> list[dict[str, Any]]:
    """Return section ranges using the same boundary rules as the parser."""
    starts: list[int] = []
    for index, raw in enumerate(lines):
        heading = raw.strip().lstrip("#").strip()
        if _SECTION_HEADING_LINE_RE.match(
            heading
        ) or _BOUNDARY_HEADING_LINE_RE.match(heading):
            starts.append(index)
    starts.append(len(lines))
    blocks: list[dict[str, Any]] = []
    for position in range(len(starts) - 1):
        start = starts[position]
        heading = lines[start].strip().lstrip("#").strip()
        blocks.append(
            {
                "heading": heading,
                "start": start,
                "end": starts[position + 1],
            }
        )
    return blocks


def _locate_entry_spans(
    body_lines: list[str],
    entries: list[dict[str, Any]],
) -> list[tuple[int, int] | None]:
    """Locate each parsed entry verbatim inside the section body lines."""
    plain = [line.rstrip("\r\n") for line in body_lines]
    cursor = 0
    spans: list[tuple[int, int] | None] = []
    for entry in entries:
        targets = [
            line.strip()
            for line in str(entry.get("original") or "").split("\n")
            if line.strip()
        ]
        if not targets:
            spans.append(None)
            continue
        index = cursor
        while index < len(plain) and plain[index].strip() != targets[0]:
            index += 1
        if index >= len(plain):
            spans.append(None)
            continue
        first = index
        last = index
        index += 1
        matched = True
        for target in targets[1:]:
            while index < len(plain) and plain[index].strip() != target:
                index += 1
            if index >= len(plain):
                matched = False
                break
            last = index
            index += 1
        if not matched:
            spans.append(None)
            continue
        spans.append((first, last + 1))
        cursor = last + 1
    return spans


def _render_project_selection(
    content: str,
    selection: list[dict[str, str]],
    presets: dict[str, Any] | None = None,
) -> tuple[str | None, list[str], str | None]:
    """Render selected projects by moving exact source entries only.

    Non-project sections are inherited verbatim. A module section is rewritten
    only when at least one of its entries is selected: chosen entries are
    emitted in ``selection`` order (their source text is kept intact) and the
    remaining entries of that section are dropped. Sections with no selected
    entry stay untouched so unrelated experience sections are never silently
    deleted. Empty selection inherits the whole source verbatim.
    """
    effective = _effective_strategy_presets(presets)
    records = _project_records(content)
    if not records:
        if selection:
            return None, [
                item["project_key"] for item in selection
            ], "projects_unparsed"
        return content, [], "projects_unparsed"
    if not selection:
        return content, [], None
    by_key = {item["project_key"]: item for item in records}
    missing = [
        item["project_key"]
        for item in selection
        if item["project_key"] not in by_key
    ]
    if missing:
        return None, missing, None

    if not effective["reorder_keeps_content"]:
        return content, [], None

    lines = content.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in content else "\n"
    selection_keys = [item["project_key"] for item in selection]
    blocks = _section_blocks(lines)
    output: list[str] = []
    cursor = 0
    module_cursor = 0
    for block in blocks:
        start = block["start"]
        end = block["end"]
        output.extend(lines[cursor:start])
        cursor = end
        heading = block["heading"]
        section_modules: list[dict[str, Any]] = []
        if _SECTION_HEADING_LINE_RE.match(heading):
            while (
                module_cursor < len(records)
                and records[module_cursor]["section"] == heading
            ):
                section_modules.append(records[module_cursor])
                module_cursor += 1
        if not section_modules:
            output.extend(lines[start:end])
            continue
        section_keys = {item["project_key"] for item in section_modules}
        chosen = [
            item for item in selection if item["project_key"] in section_keys
        ]
        if not chosen:
            output.extend(lines[start:end])
            continue
        spans = _locate_entry_spans(
            lines[start + 1 : end], section_modules
        )
        if any(span is None for span in spans):
            output.extend(lines[start:end])
            continue
        located = [span for span in spans if span is not None]
        prefix = "".join(lines[start + 1 : start + 1 + located[0][0]])
        suffix = "".join(lines[start + 1 + located[-1][1] : end])
        pieces: dict[str, str] = {}
        for module, span in zip(section_modules, spans):
            if span is None:
                continue
            piece = "".join(
                lines[start + 1 + span[0] : start + 1 + span[1]]
            )
            if not piece.endswith(("\n", "\r")):
                piece += newline
            pieces[module["project_key"]] = piece
        if effective["order_is_narrative"]:
            ordered = [
                pieces[key] for key in selection_keys if key in pieces
            ]
        else:
            selected_keys = set(selection_keys)
            ordered = [
                pieces[module["project_key"]]
                for module in section_modules
                if module["project_key"] in pieces
                and module["project_key"] in selected_keys
            ]
        body = ""
        for piece in ordered:
            if body:
                body += newline
            body += piece
        output.append(lines[start])
        output.append(prefix)
        output.append(body)
        output.append(suffix)
    output.extend(lines[cursor:])
    return "".join(output), [], None


def _direction_or_error(
    tenant_id: str, direction_id: str
) -> dict[str, Any]:
    direction = context._resumes.get_resume_direction(
        tenant_id, direction_id
    )
    if direction is None or direction.get("archived"):
        raise ResumeLibraryError(
            "direction_not_found",
            "Direction not found",
            status_code=404,
        )
    return direction


def _canonical_source_or_error(
    tenant_id: str, source_resume_id: str
) -> dict[str, Any]:
    source = context._resumes.get_master_resume(
        tenant_id, source_resume_id
    )
    if source is None:
        raise ResumeLibraryError(
            "source_resume_not_found",
            "Source master resume not found",
            status_code=404,
        )
    if source.get("kind") == "variant":
        raise ResumeLibraryError(
            "source_resume_required",
            "A variant must use a canonical master resume",
            status_code=422,
        )
    return source


def list_resume_directions(
    tenant_id: str, *, include_archived: bool = False
) -> dict[str, Any]:
    return {
        "directions": context._resumes.list_resume_directions(
            tenant_id, include_archived=include_archived
        )
    }


def match_resume_directions(
    tenant_id: str, content: str
) -> dict[str, Any]:
    """Deterministic direction pre-selection for the import confirmation.

    The match is a pre-selection only: it returns the tenant's active
    directions whose known keywords appear in the resume, each with the
    matched terms as the visible reason. The user can change or skip every
    candidate; no direction is created or assigned here.
    """
    directions = context._resumes.list_resume_directions(tenant_id)
    norm = re.sub(r"\s+", "", (content or "")).lower()
    candidates: list[dict[str, Any]] = []
    for direction in directions:
        name = str(direction.get("name") or "").strip()
        terms = list(_DIRECTION_TERMS.get(name, ()))
        if not terms:
            words = [
                word
                for word in re.split(r"[·/、\s]+", name)
                if len(word) >= 2
            ]
            terms = words
        matched = [
            term
            for term in terms
            if term and term.replace(" ", "").lower() in norm
        ]
        if matched:
            candidates.append(
                {
                    "direction_id": direction["direction_id"],
                    "name": name,
                    "matched": matched[:8],
                    "reason": f"命中关键词：{'、'.join(matched[:8])}",
                }
            )
    candidates.sort(
        key=lambda item: len(item["matched"]), reverse=True
    )
    return {"candidates": candidates}


def create_resume_direction(
    tenant_id: str, name: str, description: str = ""
) -> dict[str, Any]:
    return context._resumes.create_resume_direction(
        tenant_id, name, description
    )


def update_resume_direction(
    tenant_id: str, direction_id: str, changes: dict[str, Any]
) -> dict[str, Any]:
    updated = context._resumes.update_resume_direction(
        tenant_id, direction_id, changes
    )
    if updated is None:
        raise ResumeLibraryError(
            "direction_not_found",
            "Direction not found",
            status_code=404,
        )
    return updated


def reorder_resume_directions(
    tenant_id: str, direction_ids: list[str]
) -> dict[str, Any]:
    return {
        "directions": context._resumes.reorder_resume_directions(
            tenant_id, direction_ids
        )
    }


def list_resume_variants(
    tenant_id: str, *, include_archived: bool = False
) -> dict[str, Any]:
    return {
        "variants": context._resumes.list_resume_variants(
            tenant_id, include_archived=include_archived
        )
    }


def get_resume_variant_detail(
    tenant_id: str, variant_id: str
) -> dict[str, Any]:
    variant = context._resumes.get_resume_variant(tenant_id, variant_id)
    if variant is None:
        raise ResumeLibraryError(
            "variant_not_found", "Variant not found", status_code=404
        )
    source_id = variant.get("source_resume_id")
    source = (
        context._resumes.get_master_resume(tenant_id, source_id)
        if source_id
        else None
    )
    inspection = inspect_resume_projects(
        (source or {}).get("content") or ""
    )
    carrier = context._resumes.get_master_resume(
        tenant_id, variant_id
    )
    rendered_content = (carrier or {}).get("content") or ""
    variant = dict(variant)
    variant["content"] = rendered_content
    variant["content_preview"] = re.sub(
        r"\s+", " ", rendered_content
    ).strip()[:240]
    variant["available_projects"] = inspection["projects"]
    variant["warning"] = (
        None
        if source is not None
        else "source_missing"
    ) or inspection["reason"]
    return variant


def create_resume_variant(
    tenant_id: str,
    *,
    direction_id: str,
    source_resume_id: str,
    name: str | None,
    selected_projects: list[Any] | None,
    project_rules: list[Any] | None,
    strategy_presets: dict[str, Any] | None,
    sync_mode: str | None,
) -> dict[str, Any]:
    if not str(source_resume_id or "").strip():
        raise ResumeLibraryError(
            "source_resume_required",
            "A canonical source master resume is required",
            status_code=422,
        )
    direction = _direction_or_error(tenant_id, direction_id)
    source = _canonical_source_or_error(tenant_id, source_resume_id)
    rules = _normalize_project_rules(project_rules)
    presets = _normalize_strategy_presets(strategy_presets)
    selection = _normalize_project_selection(
        selected_projects,
        max_projects=(
            3 if presets.get("max_three_projects", True) else None
        ),
    )
    mode = _validate_sync_mode(sync_mode)
    source_content = source.get("content") or ""
    if not source_content.strip():
        raise ResumeLibraryError(
            "source_resume_required",
            "Source master resume content is empty",
            status_code=422,
        )
    records = {
        item["project_key"]: item
        for item in _project_records(source_content)
    }
    if selection:
        missing = [
            item["project_key"]
            for item in selection
            if item["project_key"] not in records
        ]
        if missing:
            raise ResumeLibraryError(
                "project_key_unresolved",
                "One or more selected project keys are not present in the source",
                status_code=422,
            )
        selection = [
            {
                "project_key": item["project_key"],
                "title": records[item["project_key"]]["title"],
                "section": records[item["project_key"]]["section"],
            }
            for item in selection
        ]
    _enforce_strategy_preset_selection(selection, presets)
    rendered, _, warning = _render_project_selection(
        source_content, selection, _effective_strategy_presets(presets)
    )
    if rendered is None:
        raise ResumeLibraryError(
            "project_key_unresolved",
            "One or more selected project keys are not present in the source",
            status_code=422,
        )
    variant_name = (
        str(name or "").strip() or direction["name"]
    )[:200]
    if not variant_name:
        raise ResumeLibraryError(
            "source_resume_required",
            "Variant name is required",
            status_code=422,
        )
    created = context._resumes.create_resume_variant(
        tenant_id,
        direction_id=direction_id,
        source_resume_id=source_resume_id,
        title=variant_name,
        content=rendered,
        selected_projects=selection,
        project_rules=rules,
        strategy_presets=presets,
        sync_mode=mode,
        source_version=source["current_version"],
        source_sha256=_resume_sha256(source_content),
        sync_state="current",
        sync_error=None,
    )
    created = dict(created)
    created["available_projects"] = inspect_resume_projects(
        source_content
    )["projects"]
    created["warning"] = warning
    return created


def update_resume_variant_config(
    tenant_id: str,
    variant_id: str,
    changes: dict[str, Any],
    *,
    sync_after: bool = True,
) -> dict[str, Any]:
    variant = context._resumes.get_resume_variant(tenant_id, variant_id)
    if variant is None:
        raise ResumeLibraryError(
            "variant_not_found", "Variant not found", status_code=404
        )
    normalized: dict[str, Any] = {}
    if changes.get("direction_id") is not None:
        normalized["direction_id"] = str(changes["direction_id"])
    if changes.get("name") is not None:
        normalized["name"] = str(changes["name"])
    if "selected_projects" in changes and changes["selected_projects"] is not None:
        effective_presets = dict(
            variant.get("strategy_presets") or {}
        )
        if "strategy_presets" in changes:
            effective_presets.update(
                _normalize_strategy_presets(changes["strategy_presets"])
            )
        selection = _normalize_project_selection(
            changes["selected_projects"],
            max_projects=(
                3
                if effective_presets.get("max_three_projects", True)
                else None
            ),
        )
        source_id = variant.get("source_resume_id") or ""
        source = (
            context._resumes.get_master_resume(tenant_id, source_id)
            if source_id
            else None
        )
        records = (
            {
                item["project_key"]: item
                for item in _project_records(
                    source.get("content") or ""
                )
            }
            if source is not None
            else None
        )
        if records is not None:
            missing = [
                item["project_key"]
                for item in selection
                if item["project_key"] not in records
            ]
            if missing:
                raise ResumeLibraryError(
                    "project_key_unresolved",
                    "One or more selected project keys are not present in "
                    "the source",
                    status_code=422,
                )
        normalized["selected_projects"] = [
            {
                "project_key": item["project_key"],
                "title": (
                    records[item["project_key"]]["title"]
                    if records is not None
                    and item["project_key"] in records
                    else item.get("title", "")
                ),
                "section": (
                    records[item["project_key"]]["section"]
                    if records is not None
                    and item["project_key"] in records
                    else item.get("section", "")
                ),
            }
            for item in selection
        ]
    if "project_rules" in changes and changes["project_rules"] is not None:
        normalized["project_rules"] = _normalize_project_rules(
            changes["project_rules"]
        )
    if "strategy_presets" in changes:
        normalized["strategy_presets"] = {
            **(variant.get("strategy_presets") or {}),
            **_normalize_strategy_presets(changes["strategy_presets"]),
        }
    effective_presets = _effective_strategy_presets(
        {
            **(variant.get("strategy_presets") or {}),
            **(
                _normalize_strategy_presets(changes["strategy_presets"])
                if "strategy_presets" in changes
                else {}
            ),
        }
    )
    candidate_selection = (
        normalized["selected_projects"]
        if "selected_projects" in normalized
        else list(variant.get("selected_projects") or [])
    )
    _enforce_strategy_preset_selection(candidate_selection, effective_presets)
    if changes.get("sync_mode") is not None:
        normalized["sync_mode"] = _validate_sync_mode(
            changes["sync_mode"]
        )
    updated = context._resumes.update_resume_variant_config(
        tenant_id, variant_id, normalized
    )
    if updated is None:
        raise ResumeLibraryError(
            "variant_not_found", "Variant not found", status_code=404
        )
    if sync_after and updated.get("source_resume_id"):
        previous_keys = [
            str(item.get("project_key") or "")
            for item in (variant.get("selected_projects") or [])
        ]
        current_keys = [
            str(item.get("project_key") or "")
            for item in (updated.get("selected_projects") or [])
        ]
        selection_changed = previous_keys != current_keys
        presets_changed = "strategy_presets" in normalized
        if updated.get("sync_mode") == "auto" and (
            normalized.get("selected_projects") is not None
            or normalized.get("sync_mode") == "auto"
            or presets_changed
        ):
            return sync_resume_variant(tenant_id, variant_id)["variant"]
        if (
            (selection_changed or presets_changed)
            and updated.get("sync_state") != "source_missing"
        ):
            stale = context._resumes.set_variant_sync_state(
                tenant_id,
                variant_id,
                "stale",
                (
                    "项目选择已变更，等待同步"
                    if selection_changed
                    else "策略预设已变更，等待同步"
                ),
            )
            if stale is not None:
                return stale
    return updated


def sync_resume_variant(
    tenant_id: str, variant_id: str
) -> dict[str, Any]:
    variant = context._resumes.get_resume_variant(tenant_id, variant_id)
    if variant is None:
        raise ResumeLibraryError(
            "variant_not_found", "Variant not found", status_code=404
        )
    if variant.get("archived"):
        raise ResumeLibraryError(
            "variant_archived", "Variant is archived", status_code=409
        )
    source_id = variant.get("source_resume_id")
    if not source_id:
        updated = context._resumes.set_variant_sync_state(
            tenant_id, variant_id, "source_missing", "来源已解除绑定"
        )
        return {"variant": updated, "changed": False, "warning": None}
    source = context._resumes.get_master_resume(tenant_id, source_id)
    if source is None:
        updated = context._resumes.set_variant_sync_state(
            tenant_id,
            variant_id,
            "source_missing",
            "来源主简历已不存在",
        )
        return {"variant": updated, "changed": False, "warning": None}
    source_content = source.get("content") or ""
    presets = _effective_strategy_presets(variant.get("strategy_presets"))
    selection = list(variant.get("selected_projects") or [])
    try:
        _enforce_strategy_preset_selection(selection, presets)
    except ResumeLibraryError as exc:
        updated = context._resumes.set_variant_sync_state(
            tenant_id, variant_id, "needs_review", exc.reason
        )
        return {"variant": updated, "changed": False, "warning": None}
    try:
        rendered, missing, warning = _render_project_selection(
            source_content,
            selection,
            presets,
        )
    except Exception as exc:
        logger.exception(
            "Variant sync render failed variant=%s", variant_id
        )
        updated = context._resumes.set_variant_sync_state(
            tenant_id,
            variant_id,
            "error",
            f"本地同步失败：{type(exc).__name__}",
        )
        return {"variant": updated, "changed": False, "warning": None}
    if missing or rendered is None:
        updated = context._resumes.set_variant_sync_state(
            tenant_id,
            variant_id,
            "needs_review",
            "未匹配项目键：" + ", ".join(missing or ["unknown"]),
        )
        return {"variant": updated, "changed": False, "warning": warning}
    carrier = context._resumes.get_master_resume(
        tenant_id, variant_id
    )
    previous = (carrier or {}).get("content") or ""
    try:
        updated = context._resumes.apply_variant_sync(
            tenant_id,
            variant_id,
            source_version=source["current_version"],
            source_sha256=_resume_sha256(source_content),
            content=rendered,
            state="current",
            error=None,
        )
    except Exception as exc:
        logger.exception(
            "Variant sync persist failed variant=%s", variant_id
        )
        updated = context._resumes.set_variant_sync_state(
            tenant_id,
            variant_id,
            "error",
            f"本地同步失败：{type(exc).__name__}",
        )
        return {"variant": updated, "changed": False, "warning": warning}
    result = dict(updated or variant)
    result["available_projects"] = inspect_resume_projects(
        source_content
    )["projects"]
    result["warning"] = warning
    return {
        "variant": result,
        "changed": rendered != previous,
        "warning": warning,
    }


def detach_resume_variant(
    tenant_id: str, variant_id: str
) -> dict[str, Any]:
    updated = context._resumes.detach_resume_variant(
        tenant_id, variant_id
    )
    if updated is None:
        raise ResumeLibraryError(
            "variant_not_found", "Variant not found", status_code=404
        )
    return updated


def rebind_resume_variant(
    tenant_id: str, variant_id: str, source_resume_id: str
) -> dict[str, Any]:
    if not str(source_resume_id or "").strip():
        raise ResumeLibraryError(
            "source_resume_required",
            "A canonical source master resume is required",
            status_code=422,
        )
    _canonical_source_or_error(tenant_id, source_resume_id)
    updated = context._resumes.rebind_resume_variant(
        tenant_id, variant_id, source_resume_id
    )
    if updated is None:
        raise ResumeLibraryError(
            "variant_not_found", "Variant not found", status_code=404
        )
    return sync_resume_variant(tenant_id, variant_id)["variant"]


def sync_after_source_change(
    tenant_id: str, source_resume_id: str
) -> None:
    """Sync auto variants after source save/rollback; never raises."""
    for variant_id in context._resumes.list_variant_ids_for_source(
        tenant_id, source_resume_id
    ):
        variant = context._resumes.get_resume_variant(
            tenant_id, variant_id
        )
        if variant is None:
            continue
        try:
            if variant.get("sync_mode") == "auto":
                sync_resume_variant(tenant_id, variant_id)
            elif variant.get("sync_state") == "current":
                context._resumes.set_variant_sync_state(
                    tenant_id,
                    variant_id,
                    "stale",
                    "来源主简历已有新版本，等待手动同步",
                )
        except Exception as exc:  # source save must still succeed
            logger.exception(
                "Variant sync failed source=%s variant=%s",
                source_resume_id,
                variant_id,
            )
            context._resumes.set_variant_sync_state(
                tenant_id,
                variant_id,
                "error",
                f"本地同步失败：{type(exc).__name__}",
            )


def resume_projects_payload(
    tenant_id: str, resume_id: str
) -> dict[str, Any]:
    resume = context._resumes.get_master_resume(tenant_id, resume_id)
    if resume is None:
        raise ResumeLibraryError(
            "source_resume_not_found",
            "Master resume not found",
            status_code=404,
        )
    content = resume.get("content") or ""
    inspection = inspect_resume_projects(content)
    return {
        "source_version": resume["current_version"],
        "source_sha256": _resume_sha256(content),
        "projects": inspection["projects"],
        "reason": inspection["reason"],
    }
