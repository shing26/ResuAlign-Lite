"""Tenant-scoped Job Library store for the workbench."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import statistics
import time
import unicodedata
import urllib.parse
import uuid
from datetime import datetime
from typing import Any, Optional, Sequence

from ..alignment_lifecycle import gap_report_has_gap
from ..store_base import UserStoreError, _SqliteStore
from ..vector_index import VECTOR_TABLES_SQL
from .models import (
    JOB_FUNCTIONS,
    JOB_STATUSES,
    JOB_STATUSES_CANONICAL,
    RULE_TYPES,
    SENIORITIES,
    TAILOR_FOCUSES,
    TAILOR_GRANULARITIES,
    _effective_choices,
)
from .status_lifecycle import (
    StatusTransitionError,
    _status_filter_values,
    _validate_status,
    allowed_transition_targets,
    can_transition_status,
    canonical_status,
    is_terminal_status,
    status_label,
    status_lifecycle_fields,
    validate_status_transition,
)

__all__ = [
    "ADVANCE_BUCKETS",
    "JOB_FUNCTIONS",
    "JOB_STATUSES",
    "JOB_STATUSES_CANONICAL",
    "JobLibraryStore",
    "RULE_TYPES",
    "SENIORITIES",
    "TAILOR_FOCUSES",
    "TAILOR_GRANULARITIES",
    "advance_bucket",
    "canonical_status",
    "job_needs_preanalyze",
    "status_label",
    "status_lifecycle_fields",
    "validate_status_transition",
    "can_transition_status",
    "is_terminal_status",
    "allowed_transition_targets",
    "StatusTransitionError",
    "normalize_import_date",
    "validate_edit_date",
]

# 投递结果归因枚举：记录"这份定稿投出去的结局"，用于验证对齐质量
# （对齐 vs 未对齐简历的通过率）。空串清除（ADR-0027 clear-on-empty）。
APPLICATION_RESULTS = ("screen_pass", "ats_reject", "no_response", "other")
ALIGNMENT_REASONS = (
    "no_gap",
    "no_safe_rewrite",
    "model_failed",
)

# 「待推进」五桶：职位页分组条与看板 chip 共用同一组键。
# 顺序即「离完成由近到远」，前端按这个顺序渲染分段条。
ADVANCE_BUCKETS = (
    "pending_draft",
    "unanalyzed",
    "unaligned",
    "failed",
    "finalized",
)


def job_needs_preanalyze(job: dict[str, Any]) -> bool:
    """Return True when a job has JD text but no stored preanalysis product.

    This is the single skip predicate for the bulk sweep: a job is only
    re-analyzed when it has no ``jd_profile`` yet, or its classification is
    still pending (a failed earlier attempt).
    """
    if not (job.get('jd_text') or '').strip():
        return False
    if job.get('classification_pending'):
        return True
    return not job.get('jd_profile')


def advance_bucket(job: dict[str, Any]) -> str | None:
    """Classify one library job into its 「待推进」 bucket.

    The five buckets are mutually exclusive and ordered by how close the job
    is to being finished. Jobs without a JD body fall into **no** bucket: the
    「未预分析」 lane must stay drainable by the bulk sweep, so rows that can
    never be analysed must not inflate it.

    Accepts either the JD body itself (``jd_text``) or a precomputed
    ``has_jd_body`` flag — the dashboard projection computes the flag in SQL
    so it never has to load every JD body.

    Keep this in sync with ``_ADVANCE_SQL_CONDITIONS`` below — the SQL side is
    the same rule expressed as a filter so it can run before LIMIT/OFFSET.
    """
    has_body = job.get('has_jd_body')
    if has_body is None:
        has_body = bool(str(job.get('jd_text') or '').strip())
    if not has_body:
        return None
    status = str(job.get('alignment_status') or 'idle')
    if status == 'failed':
        return 'failed'
    if status == 'succeeded':
        if int(job.get('final_draft_version') or 0) > 0:
            return 'finalized'
        if int(job.get('usable_diffs') or 0) >= 1:
            return 'pending_draft'
        # 无缺口 / 无安全改写：已完成且无可采纳项，不进入任何待推进桶。
        return None
    if status in {'queued', 'running'}:
        return None
    if job_needs_preanalyze(job):
        return 'unanalyzed'
    return 'unaligned'


_HAS_JD_SQL = "trim(coalesce(jd_text, '')) <> ''"
_NO_PROFILE_SQL = (
    "coalesce(trim(jd_profile_json), '') IN ('', 'null', '{}')"
)

# Same rule as ``advance_bucket`` expressed as SQL. Every branch starts from
# 「has a JD body」 so the no-JD rows stay out of all five buckets.
_ADVANCE_SQL_CONDITIONS = {
    'pending_draft': (
        f"{_HAS_JD_SQL} AND coalesce(alignment_status, 'idle') = 'succeeded' "
        "AND coalesce(final_draft_version, 0) = 0 "
        "AND coalesce(usable_diffs, 0) >= 1"
    ),
    'finalized': (
        f"{_HAS_JD_SQL} AND coalesce(alignment_status, 'idle') = 'succeeded' "
        "AND coalesce(final_draft_version, 0) > 0"
    ),
    'failed': (
        f"{_HAS_JD_SQL} AND coalesce(alignment_status, 'idle') = 'failed'"
    ),
    'unanalyzed': (
        f"{_HAS_JD_SQL} AND coalesce(alignment_status, 'idle') = 'idle' "
        f"AND ({_NO_PROFILE_SQL} OR coalesce(classification_pending, 0) = 1)"
    ),
    'unaligned': (
        f"{_HAS_JD_SQL} AND coalesce(alignment_status, 'idle') = 'idle' "
        f"AND NOT ({_NO_PROFILE_SQL}) "
        "AND coalesce(classification_pending, 0) = 0"
    ),
}


def _human_alignment_error(message: str | None) -> str | None:
    """Return the user-facing error while preserving the stored machine form."""
    text = str(message or "").strip()
    if text.startswith("no_output:"):
        text = text.split(":", 1)[1].strip()
    return text or None


def _parse_gap_report(value: Any) -> dict[str, Any] | None:
    try:
        parsed = json.loads(value) if value else None
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _parse_diff_id_list(value: Any) -> list[str]:
    """Return a stored diff-id JSON array as a sorted unique string list."""
    try:
        parsed = json.loads(value) if value else []
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return sorted({str(item) for item in parsed if str(item)})


def _derive_alignment_reason(
    alignment_status: str | None,
    alignment_reason: str | None,
    usable_diffs: int,
    gap_report: dict[str, Any] | None,
) -> str | None:
    """Derive the public terminal reason for persisted and legacy rows."""
    stored_reason = alignment_reason or ""
    if stored_reason in ALIGNMENT_REASONS:
        return stored_reason
    if alignment_status == "failed":
        return "model_failed"
    if alignment_status == "succeeded" and usable_diffs == 0:
        return "model_failed" if gap_report_has_gap(gap_report) else "no_gap"
    return None


def _validate_alignment_reason(alignment_reason: str | None) -> None:
    if (
        alignment_reason is not None
        and alignment_reason != ""
        and alignment_reason not in ALIGNMENT_REASONS
    ):
        raise UserStoreError(f"Invalid alignment_reason: {alignment_reason}")


_JOB_UPDATE_PARAMETERS = (
    "title",
    "jd_text",
    "company",
    "location",
    "salary_min",
    "salary_max",
    "salary_currency",
    "source_type",
    "source_url",
    "job_function",
    "seniority",
    "tech_tags",
    "status",
    "classification_pending",
    "final_draft",
    "final_draft_updated_at",
    "final_draft_version",
    "posting_date",
    "applied_at",
    "next_step",
    "notes",
    "offer_at",
    "rejected_at",
    "next_step_due_at",
    "interview_stage",
    "match_stale",
    "jd_profile",
    "gap_report",
    "match_score",
    "match_score_detail",
    "match_reason",
    "match_updated_at",
    "alignment_status",
    "alignment_reason",
    "diffs",
    "invalid_diffs",
    "draft",
    "eval_score",
    "model",
    "prompt_version",
    "generated_at",
    "workbench_job_id",
    "workbench_resume_id",
    "workbench_resume_version",
    "tailor_granularity",
    "tailor_focus",
    "custom_prompt",
    "allowed_job_functions",
    "allowed_seniorities",
    "last_alignment_error",
    "application_result",
    "deadline",
)

# Policy inputs for enum validation. They are never persisted as columns.
_JOB_UPDATE_CONSTRAINT_PARAMETERS = (
    "allowed_job_functions",
    "allowed_seniorities",
)


def _collect_job_update_fields(scope: dict[str, Any]) -> dict[str, Any]:
    """Snapshot ``update_job`` parameters plus enum-validation policy inputs."""
    fields = {name: scope[name] for name in _JOB_UPDATE_PARAMETERS}
    fields.update(
        {name: scope[name] for name in _JOB_UPDATE_CONSTRAINT_PARAMETERS}
    )
    return fields


_JOB_UPDATE_SIMPLE_FIELDS = (
    ("title", "title", lambda _store, value: value.strip() or "未命名岗位"),
    ("jd_text", "jd_text", lambda _store, value: value.strip()),
    ("company", "company", None),
    ("location", "location", None),
    ("salary_min", "salary_min", None),
    ("salary_max", "salary_max", None),
    ("salary_currency", "salary_currency", None),
    ("source_type", "source_type", None),
    ("source_url", "source_url", None),
    ("job_function", "job_function", None),
    ("seniority", "seniority", None),
    ("status", "status", None),
    ("classification_pending", "classification_pending", None),
    ("final_draft", "final_draft", None),
    ("final_draft_updated_at", "final_draft_updated_at", None),
    ("final_draft_version", "final_draft_version", None),
    ("posting_date", "posting_date", None),
    ("match_stale", "match_stale", None),
    ("match_score", "match_score", None),
    ("match_reason", "match_reason", None),
    ("match_updated_at", "match_updated_at", None),
    ("alignment_status", "alignment_status", None),
    ("draft", "draft", None),
    ("model", "model", None),
    ("prompt_version", "prompt_version", None),
    ("generated_at", "generated_at", None),
    ("workbench_job_id", "workbench_job_id", None),
    ("workbench_resume_id", "workbench_resume_id", None),
    ("workbench_resume_version", "workbench_resume_version", None),
    ("tailor_granularity", "tailor_granularity", None),
    ("tailor_focus", "tailor_focus", None),
    ("custom_prompt", "custom_prompt", None),
    ("last_alignment_error", "last_alignment_error", None),
)

_JOB_UPDATE_JSON_FIELDS = (
    (
        "tech_tags",
        "tech_tags",
        lambda store, value: json.dumps(
            store._normalize_tags(value), ensure_ascii=False
        ),
    ),
    ("jd_profile", "jd_profile_json", lambda _store, value: json.dumps(
        value, ensure_ascii=False
    )),
    ("gap_report", "gap_report_json", lambda _store, value: json.dumps(
        value, ensure_ascii=False
    )),
    (
        "match_score_detail",
        "match_score_detail_json",
        lambda _store, value: json.dumps(value, ensure_ascii=False),
    ),
    ("diffs", "diffs_json", lambda _store, value: json.dumps(
        value, ensure_ascii=False
    )),
    ("invalid_diffs", "invalid_diffs_json", lambda _store, value: json.dumps(
        value, ensure_ascii=False
    )),
    ("eval_score", "eval_score_json", lambda _store, value: json.dumps(
        value, ensure_ascii=False
    )),
)

_DATE_FIELDS = (
    "posting_date",
    "applied_at",
    "offer_at",
    "rejected_at",
    "deadline",
)


def normalize_import_date(value: Any) -> tuple[str | None, str | None]:
    """Normalize an imported date to YYYY-MM-DD.

    Returns ``(normalized, error)``. Non-padded values like ``2026-8-14``
    are normalized to ``2026-08-14``. Unparseable values return
    ``(None, reason)`` so the caller can drop the field and list the error.
    """
    import re as _re

    if value is None:
        return None, None
    text = str(value or "").strip()
    if not text:
        return None, None
    # Accept ISO datetime and take its date prefix.
    candidate = text[:10]
    match = _re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", candidate)
    if not match:
        return None, f"invalid date: {text}"
    year, month, day = (int(part) for part in match.groups())
    try:
        normalized = f"{year:04d}-{month:02d}-{day:02d}"
        datetime.strptime(normalized, "%Y-%m-%d")
    except ValueError:
        return None, f"invalid date: {text}"
    return normalized, None


def validate_edit_date(field: str, value: Any) -> str:
    """Validate a date from the direct edit path (PATCH).

    Raises :class:`UserStoreError` with an actionable message on invalid
    input. Empty string is allowed (clear-on-empty contract).

    Accepts ISO datetime (e.g. ``2026-08-01T10:00:00Z``) and preserves it.
    Non-padded dates (e.g. ``2026-8-14``) are normalized to ``YYYY-MM-DD``.
    """
    if value is None or value == "":
        return ""
    text = str(value or "").strip()
    # Accept ISO datetime and preserve it.
    if len(text) >= 10 and text[10:11] in ("T", " "):
        candidate = text[:10]
        try:
            time.strptime(candidate, "%Y-%m-%d")
        except ValueError:
            raise UserStoreError(
                f"Invalid {field}: use YYYY-MM-DD format (e.g. 2026-08-14)"
            )
        return text
    normalized, error = normalize_import_date(text)
    if error is not None:
        raise UserStoreError(
            f"Invalid {field}: use YYYY-MM-DD format (e.g. 2026-08-14)"
        )
    return normalized or ""

_JOB_UPDATE_CLEARABLE_FIELDS = (
    ("applied_at", "applied_at"),
    ("next_step", "next_step"),
    ("notes", "notes"),
    ("offer_at", "offer_at"),
    ("rejected_at", "rejected_at"),
    ("next_step_due_at", "next_step_due_at"),
    ("interview_stage", "interview_stage"),
    ("alignment_reason", "alignment_reason"),
    ("application_result", "application_result"),
    ("deadline", "deadline"),
)


def _validate_job_update(fields: dict[str, Any]) -> None:
    functions = _effective_choices(
        JOB_FUNCTIONS, fields.get("allowed_job_functions")
    )
    seniorities = _effective_choices(
        SENIORITIES, fields.get("allowed_seniorities")
    )
    job_function = fields.get("job_function")
    if job_function is not None and job_function not in functions:
        raise UserStoreError(f"Invalid job_function: {job_function}")
    seniority = fields.get("seniority")
    if seniority is not None and seniority not in seniorities:
        raise UserStoreError(f"Invalid seniority: {seniority}")
    if fields.get("status") is not None:
        fields["status"] = canonical_status(_validate_status(fields["status"]))
    # Module 6: validate date fields on the direct edit path (PATCH).
    # Invalid dates are rejected with 422 and an actionable message.
    for date_field in _DATE_FIELDS:
        if fields.get(date_field) is not None:
            fields[date_field] = validate_edit_date(
                date_field, fields[date_field]
            )
    classification_pending = fields.get("classification_pending")
    if (
        classification_pending is not None
        and classification_pending not in (0, 1)
    ):
        raise UserStoreError("classification_pending must be 0 or 1")
    final_draft = fields.get("final_draft")
    if final_draft is not None and not final_draft.strip():
        raise UserStoreError("Final draft cannot be empty")
    tailor_granularity = fields.get("tailor_granularity")
    if (
        tailor_granularity is not None
        and tailor_granularity not in TAILOR_GRANULARITIES
    ):
        raise UserStoreError(
            f"Invalid tailor_granularity: {tailor_granularity}"
        )
    tailor_focus = fields.get("tailor_focus")
    if tailor_focus is not None and tailor_focus not in TAILOR_FOCUSES:
        raise UserStoreError(f"Invalid tailor_focus: {tailor_focus}")
    if fields.get("custom_prompt") is not None:
        fields["custom_prompt"] = fields["custom_prompt"].strip()
    match_stale = fields.get("match_stale")
    if match_stale is not None and match_stale not in (0, 1):
        raise UserStoreError("match_stale must be 0 or 1")
    application_result = fields.get("application_result")
    if (
        application_result is not None
        and application_result != ""
        and application_result not in APPLICATION_RESULTS
    ):
        raise UserStoreError(
            f"Invalid application_result: {application_result}"
        )
    jd_text = fields.get("jd_text")
    if jd_text is not None and not jd_text.strip():
        raise UserStoreError("Job description text cannot be empty")
    alignment_status = fields.get("alignment_status")
    if alignment_status is not None and alignment_status not in (
        "idle",
        "queued",
        "running",
        "succeeded",
        "failed",
    ):
        raise UserStoreError(f"Invalid alignment_status: {alignment_status}")
    _validate_alignment_reason(fields.get("alignment_reason"))


_CLOSED_TERMINAL_DELIVERY_STATUSES = frozenset({"withdrawn", "rejected"})
_DELIVERED_STAGE_STATUSES = frozenset({"applied", "interview"})
# B20-D (Q1=A): bulk must also guard the offer stage; PATCH keeps the
# original target set so its behavior and messages are unchanged.
_BULK_GUARDED_DELIVERY_STATUSES = frozenset({"applied", "interview", "offer"})


def _is_closed_terminal_delivery_transition(
    current_status: str | None,
    target_status: str | None,
    *,
    targets: frozenset[str] = _DELIVERED_STAGE_STATUSES,
) -> bool:
    """True when a closed terminal status targets a delivered stage."""
    return (
        canonical_status(current_status or "")
        in _CLOSED_TERMINAL_DELIVERY_STATUSES
        and canonical_status(target_status or "") in targets
    )


def _closed_terminal_without_delivery_fact(
    current_status: str | None,
    target_status: str | None,
    *,
    has_application: bool,
    targets: frozenset[str] = _DELIVERED_STAGE_STATUSES,
) -> bool:
    """Issue B20-A (item 1): a closed terminal job without an application row
    must not enter or be marked as a delivered stage.

    Pure predicate shared by the PATCH lifecycle guard and the B20-D bulk
    follow-up. Callers choose the guarded target set via ``targets``; PATCH
    keeps the default set unchanged while bulk includes ``offer``.
    """
    return not has_application and _is_closed_terminal_delivery_transition(
        current_status, target_status, targets=targets
    )


_ACTIVE_APPLICATION_STAGE_STATUSES = frozenset({"applied", "interview", "offer"})
_TERMINAL_APPLICATION_STATUSES = frozenset({"offer", "withdrawn", "rejected"})


def _aligned_application_status(
    existing_status: str | None,
    job_status: str | None,
) -> str | None:
    """Issue B20-B (item 2): target status for a terminal application row.

    Pure predicate shared by the application-sync write paths. When the job
    projection has already moved to an active stage while the fact source is
    still stuck on a terminal status (for example revived ``withdrawn`` /
    ``offer`` / ``rejected`` -> ``applied``), return the job's canonical
    stage so the caller can align ``job_applications.status``. A non-revive
    append-only move leaves the job status terminal, and a later-stage
    application (``interview``) is never downgraded, so both return ``None``.
    """
    current = canonical_status(job_status or "")
    existing = canonical_status(existing_status or "")
    if (
        current in _ACTIVE_APPLICATION_STAGE_STATUSES
        and existing in _TERMINAL_APPLICATION_STATUSES
        and current != existing
    ):
        return current
    return None


def _resolve_job_update_lifecycle(
    store: "JobLibraryStore",
    tenant_id: str,
    job_id: str,
    fields: dict[str, Any],
    *,
    revive: bool = False,
) -> tuple[bool, str | None, bool]:
    """Resolve status transitions and return ``(append_only, applied_at, found)``."""
    status = fields.get("status")
    # B20-A (Q2=A): an applied_at-only edit can imply delivery. When status is
    # absent and applied_at is empty (omitted/clear), keep the old fast path.
    if status is None and not fields.get("applied_at"):
        return False, None, True
    current = store.get_job(tenant_id, job_id)
    if current is None:
        return False, None, False
    current_status = canonical_status(current.get("status"))
    if status is None:
        if _is_closed_terminal_delivery_transition(current_status, "applied"):
            has_application = (
                store.get_job_application(tenant_id, job_id) is not None
            )
            if _closed_terminal_without_delivery_fact(
                current_status,
                "applied",
                has_application=has_application,
            ):
                raise StatusTransitionError(
                    "从未投递的岗位不能通过编辑投递日期隐式记录投递；"
                    "请使用记录投递或先重新打开为草稿"
                )
        return False, None, True
    target_status = canonical_status(status)
    if _is_closed_terminal_delivery_transition(current_status, target_status):
        has_application = (
            store.get_job_application(tenant_id, job_id) is not None
        )
        if _closed_terminal_without_delivery_fact(
            current_status,
            target_status,
            has_application=has_application,
        ):
            if revive:
                # Issue #226 (Q1=A/Q2=A/Q3=A): keep the existing revive detail.
                raise StatusTransitionError(
                    "从未投递的岗位不能重新打开为已投递/面试中；"
                    "请使用记录投递或先重新打开为草稿"
                )
            # B20-A (Q1=A/Q3=A): do not enter the append-only branch for a
            # closed terminal job with no delivery fact.
            raise StatusTransitionError(
                "从未投递的岗位不能直接标记为已投递/面试中；"
                "请使用记录投递或先重新打开为草稿"
            )
    if (
        not revive
        and canonical_status(status) == "applied"
        and canonical_status(current["status"]) != "draft"
    ):
        return (
            True,
            fields.get("applied_at")
            or current.get("applied_at")
            or time.strftime("%Y-%m-%d"),
            True,
        )
    # Validate the transition (forward/skip always OK; backward only via revive).
    validate_status_transition(
        current.get("status"),
        status,
        revive=revive,
    )
    lifecycle = status_lifecycle_fields(
        current,
        status,
        provided={
            "applied_at": fields.get("applied_at"),
            "offer_at": fields.get("offer_at"),
            "rejected_at": fields.get("rejected_at"),
            "next_step": fields.get("next_step"),
            "next_step_due_at": fields.get("next_step_due_at"),
            "interview_stage": fields.get("interview_stage"),
        },
    )
    # On revive, preserve terminal timestamps (offer_at / rejected_at) so the
    # history stays intact; only clear forward-looking follow-up fields.
    if revive and is_terminal_status(current.get("status")):
        lifecycle.pop("offer_at", None)
        lifecycle.pop("rejected_at", None)
    for field, value in lifecycle.items():
        if field in fields:
            fields[field] = value
    return False, None, True


def _build_job_update_assignments(
    store: "JobLibraryStore",
    fields: dict[str, Any],
    *,
    skip_status: bool,
) -> tuple[list[str], list[Any]]:
    sets = ["updated_at = ?"]
    values: list[Any] = [time.time()]
    for field, column, converter in _JOB_UPDATE_SIMPLE_FIELDS:
        value = fields.get(field)
        if value is None or (field == "status" and skip_status):
            continue
        if converter is not None:
            value = converter(store, value)
        sets.append(f"{column} = ?")
        values.append(value)
    for field, column, converter in _JOB_UPDATE_JSON_FIELDS:
        value = fields.get(field)
        if value is None:
            continue
        sets.append(f"{column} = ?")
        values.append(converter(store, value))
    for field, column in _JOB_UPDATE_CLEARABLE_FIELDS:
        value = fields.get(field)
        if value is None:
            continue
        if value == "":
            sets.append(f"{column} = NULL")
        else:
            sets.append(f"{column} = ?")
            values.append(value)
    return sets, values

_JOB_LIBRARY_SCHEMA = """
CREATE TABLE IF NOT EXISTS library_jobs (
    job_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    title TEXT NOT NULL,
    jd_text TEXT NOT NULL,
    company TEXT,
    location TEXT,
    salary_min REAL,
    salary_max REAL,
    salary_currency TEXT NOT NULL DEFAULT 'CNY',
    source_type TEXT NOT NULL DEFAULT 'paste',
    source_url TEXT,
    job_function TEXT,
    seniority TEXT,
    tech_tags TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'draft',
    classification_pending INTEGER NOT NULL DEFAULT 0,
    final_draft TEXT,
    final_draft_updated_at REAL,
    final_draft_version INTEGER NOT NULL DEFAULT 0,
    posting_date TEXT,
    applied_at TEXT,
    next_step TEXT,
    notes TEXT,
    offer_at TEXT,
    rejected_at TEXT,
    next_step_due_at TEXT,
    application_result TEXT,
    deadline TEXT,
    interview_stage TEXT,
    match_stale INTEGER NOT NULL DEFAULT 0,
    workbench_job_id TEXT,
    workbench_resume_id TEXT,
    workbench_resume_version INTEGER,
    tailor_granularity TEXT,
    tailor_focus TEXT,
    custom_prompt TEXT,
    jd_profile_json TEXT,
    gap_report_json TEXT,
    match_score REAL,
    match_score_detail_json TEXT,
    match_reason TEXT,
    match_updated_at REAL,
    alignment_status TEXT NOT NULL DEFAULT 'idle',
    last_alignment_error TEXT,
    alignment_reason TEXT,
    diffs_json TEXT NOT NULL DEFAULT '[]',
    invalid_diffs_json TEXT NOT NULL DEFAULT '[]',
    rejected_diff_ids_json TEXT NOT NULL DEFAULT '[]',
    usable_diffs INTEGER NOT NULL DEFAULT 0,
    draft TEXT,
    eval_score_json TEXT,
    model TEXT,
    prompt_version TEXT,
    generated_at REAL,
    dedupe_key TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE(tenant_id, dedupe_key)
);
CREATE INDEX IF NOT EXISTS idx_library_jobs_tenant
    ON library_jobs(tenant_id);
CREATE INDEX IF NOT EXISTS idx_library_jobs_function
    ON library_jobs(job_function);
CREATE INDEX IF NOT EXISTS idx_library_jobs_status
    ON library_jobs(status);

CREATE TABLE IF NOT EXISTS kanban_bulk_ops (
    idempotency_key TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    request_json TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (tenant_id, idempotency_key)
);

CREATE TABLE IF NOT EXISTS automation_rules (
    rule_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    rule_type TEXT NOT NULL,
    value TEXT NOT NULL,
    label TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_automation_rules_tenant
    ON automation_rules(tenant_id);

CREATE TABLE IF NOT EXISTS application_snapshots (
    snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    version_index INTEGER NOT NULL,
    final_draft TEXT NOT NULL,
    match_score REAL,
    master_resume_id TEXT,
    applied_at TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(tenant_id, job_id, version_index)
);
CREATE INDEX IF NOT EXISTS idx_application_snapshots_job
    ON application_snapshots(tenant_id, job_id, created_at DESC);
"""


_URL_NOISE_QUERY_KEYS = frozenset(
    {
        "locale",
        "lang",
        "from",
        "src",
        "source",
        "ref",
        "referrer",
        "spm",
        "ga",
        "_ga",
        "fbclid",
        "gclid",
        "share",
        "shareid",
        "share_id",
        "activityguid",
        "activityjumppage",
    }
)


def _is_noise_query_key(key: str) -> bool:
    """Return True for tracking/locale params that never identify a posting."""
    lowered = (key or "").lower()
    return lowered in _URL_NOISE_QUERY_KEYS or lowered.startswith("utm_")


def _normalize_query(raw: str) -> str:
    pairs = [
        (key, value)
        for key, value in urllib.parse.parse_qsl(
            raw or "", keep_blank_values=True
        )
        if not _is_noise_query_key(key)
    ]
    pairs.sort()
    return urllib.parse.urlencode(pairs)


def _normalize_source_url(url: str) -> str:
    """Return a stable normalization of a source URL for dedupe.

    Posting identity on most careers sites lives in the query or the
    fragment (``?postId=``, ``?jobAdId=``, ``#/job/<uuid>``), so both are
    preserved; only known tracking/locale noise is dropped so the same
    posting shared with different tags still dedupes to one row. Stripping
    the query/fragment outright collapsed every posting on a site into a
    single key (2026-09-24 regression).

    Copy-pasted URLs arrive with stray whitespace, NFC-divergent unicode,
    and mixed percent-encoding (``%E4%B8%AD`` vs a raw 中); all three are
    normalized so the same posting shared through different channels still
    dedupes to one row. Default ports are dropped.
    """
    value = (url or "").strip()
    if not value:
        return ""
    value = unicodedata.normalize("NFC", re.sub(r"\s+", "", value))
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        return re.sub(r"[?#].*$", "", value).rstrip("/").lower()
    fragment = parts.fragment
    if "?" in fragment:
        frag_path, _, frag_query = fragment.partition("?")
        cleaned = _normalize_query(frag_query)
        fragment = f"{_normalize_percent_encoding(frag_path)}?{cleaned}" if cleaned else _normalize_percent_encoding(frag_path)
    rebuilt = urllib.parse.urlunsplit(
        (
            parts.scheme.lower(),
            _normalize_netloc(parts.netloc, parts.scheme),
            _normalize_percent_encoding(parts.path).rstrip("/"),
            _normalize_query(parts.query),
            fragment,
        )
    )
    return rebuilt.lower()


def _normalize_percent_encoding(text: str) -> str:
    """Decode then re-encode one URL component with a single convention."""
    if not text:
        return ""
    return urllib.parse.quote(
        urllib.parse.unquote(text),
        safe="/-._~!$&'()*+,;=:@",
    )


def _normalize_netloc(netloc: str, scheme: str) -> str:
    """Lowercase the host and drop the scheme's default port."""
    lowered = (netloc or "").lower()
    default_port = {"http": ":80", "https": ":443"}.get(scheme.lower())
    if default_port and lowered.endswith(default_port):
        lowered = lowered[: -len(default_port)]
    return lowered


_SALARY_UNIT_FACTORS = {"k": 1000, "千": 1000, "万": 10000}
_SALARY_RANGE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*([kK千万])?\s*[-~到至]\s*"
    r"(\d+(?:\.\d+)?)\s*([kK千万])?"
)
_SALARY_SINGLE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*([kK千万])")


def _salary_unit_factor(*units: str | None) -> int | None:
    for unit in units:
        if unit:
            return _SALARY_UNIT_FACTORS.get(unit.lower())
    return None


def _parse_salary_text(text: str | None) -> tuple[int | None, int | None]:
    """Best-effort parse of "4-6K/月" / "20-30K" / "1.2万-2万" salary text.

    A magnitude unit (K/千/万) is required: without one the number could be a
    daily rate, an experience range, or a headcount, and guessing would put
    wrong money in the library. Anything unparseable returns ``(None, None)``.
    """
    value = (text or "").replace("，", ",").strip()
    if not value:
        return None, None
    match = _SALARY_RANGE_RE.search(value)
    if match:
        factor = _salary_unit_factor(match.group(2), match.group(4))
        if factor:
            return (
                int(float(match.group(1)) * factor),
                int(float(match.group(3)) * factor),
            )
    match = _SALARY_SINGLE_RE.search(value)
    if match:
        factor = _salary_unit_factor(match.group(2))
        if factor:
            single = int(float(match.group(1)) * factor)
            return single, single
    return None, None


def _normalize_jd_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _text_dedupe_key(text: str) -> str:
    normalized = _normalize_jd_text(text)
    return "text:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _dedupe_key_for(
    source_type: str | None,
    source_url: str | None,
    text: str,
) -> str:
    """Derive the tenant-scoped dedupe key for one library job.

    URL-identified rows dedupe on the normalized source URL; everything else
    falls back to the normalized JD text hash. The import path reuses this so
    its pre-insert duplicate check looks at exactly the key ``create_job``
    would write.
    """
    normalized_url = (
        _normalize_source_url(source_url)
        if source_type == "url" and source_url
        else ""
    )
    if normalized_url:
        return "url:" + normalized_url
    return _text_dedupe_key(text)


def _dedupe_candidates(
    source_url: str | None,
    text: str | None,
    company: str | None = None,
    title: str | None = None,
    location: str | None = None,
) -> list[str]:
    """Every key that can identify this posting, strongest first.

    The same posting captured twice through different channels (a URL row
    and a pasted row) must not create two library rows, so duplicate checks
    test all candidates, not just the primary key. Identity joins the set
    only when company and title are both present: bare pastes share an
    empty identity and would collapse unrelated rows into one cluster.
    """
    candidates: list[str] = []
    normalized_url = _normalize_source_url(source_url or "")
    if normalized_url:
        candidates.append("url:" + normalized_url)
    if (text or "").strip():
        candidates.append(_text_dedupe_key(text))
    if (company or "").strip() and (title or "").strip():
        candidates.append("identity:" + _job_identity_key(company, title, location))
    return candidates


def _job_identity_key(
    company: str | None, title: str | None, location: str | None
) -> str:
    """Normalized company|title|location key for job-table dedupe.

    WorkBuddy rewrites a posting's JD body as the posting evolves, so the
    body hash is not a stable identity. Company/title/location is; the cost is
    that two genuinely distinct postings sharing all three look alike.
    """
    return "|".join(
        re.sub(r"\s+", " ", str(part or "").strip().lower())
        for part in (company, title, location)
    )


def _company_title_key(
    company: str | None, title: str | None
) -> str:
    """Normalized company+title key used by the capture duplicate hint.

    RA-INTAKE-1 treats "same company + same job title" as a hint to check
    before creating a captured job, without treating location as part of the
    hint (the same posting is often listed under several cities).
    """
    company_key = re.sub(r"\s+", " ", str(company or "").strip().lower())
    title_key = re.sub(r"\s+", " ", str(title or "").strip().lower())
    if not company_key or not title_key:
        return ""
    return f"{company_key}|{title_key}"


def _parse_due_datetime(value: str | None) -> datetime | None:
    """Parse a stored follow-up due value into an aware/local datetime."""
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _due_timestamp(value: str | None) -> float | None:
    parsed = _parse_due_datetime(value)
    return parsed.timestamp() if parsed is not None else None


def _due_date_key(value: str | None) -> str | None:
    parsed = _parse_due_datetime(value)
    return parsed.date().isoformat() if parsed is not None else None


class JobLibraryStore(_SqliteStore):
    """SQLite-backed, tenant-scoped storage for job postings."""

    # Historical single-column upgrades, one version per ALTER. Fresh
    # databases already carry these columns in _JOB_LIBRARY_SCHEMA; the
    # shared migrator records them as applied on duplicate-column failures.
    MIGRATIONS = (
        (1, "ALTER TABLE library_jobs ADD COLUMN workbench_job_id TEXT"),
        (2, "ALTER TABLE library_jobs ADD COLUMN workbench_resume_id TEXT"),
        (3, "ALTER TABLE library_jobs ADD COLUMN tailor_granularity TEXT"),
        (4, "ALTER TABLE library_jobs ADD COLUMN tailor_focus TEXT"),
        (5, "ALTER TABLE library_jobs ADD COLUMN custom_prompt TEXT"),
        (6, "ALTER TABLE library_jobs ADD COLUMN jd_profile_json TEXT"),
        (7, "ALTER TABLE library_jobs ADD COLUMN gap_report_json TEXT"),
        (8, "ALTER TABLE library_jobs ADD COLUMN match_score REAL"),
        (
            9,
            "ALTER TABLE library_jobs ADD COLUMN "
            "alignment_status TEXT NOT NULL DEFAULT 'idle'",
        ),
        (
            10,
            "ALTER TABLE library_jobs ADD COLUMN "
            "diffs_json TEXT NOT NULL DEFAULT '[]'",
        ),
        (
            11,
            "ALTER TABLE library_jobs ADD COLUMN "
            "invalid_diffs_json TEXT NOT NULL DEFAULT '[]'",
        ),
        (12, "ALTER TABLE library_jobs ADD COLUMN draft TEXT"),
        (13, "ALTER TABLE library_jobs ADD COLUMN eval_score_json TEXT"),
        (14, "ALTER TABLE library_jobs ADD COLUMN model TEXT"),
        (15, "ALTER TABLE library_jobs ADD COLUMN prompt_version TEXT"),
        (16, "ALTER TABLE library_jobs ADD COLUMN generated_at REAL"),
        (
            17,
            "ALTER TABLE library_jobs ADD COLUMN "
            "classification_pending INTEGER NOT NULL DEFAULT 0",
        ),
        (18, "ALTER TABLE library_jobs ADD COLUMN final_draft TEXT"),
        (19, "ALTER TABLE library_jobs ADD COLUMN final_draft_updated_at REAL"),
        (
            20,
            "ALTER TABLE library_jobs ADD COLUMN "
            "final_draft_version INTEGER NOT NULL DEFAULT 0",
        ),
        (21, "ALTER TABLE library_jobs ADD COLUMN applied_at TEXT"),
        (22, "ALTER TABLE library_jobs ADD COLUMN next_step TEXT"),
        (23, "ALTER TABLE library_jobs ADD COLUMN notes TEXT"),
        (24, "ALTER TABLE library_jobs ADD COLUMN offer_at TEXT"),
        (25, "ALTER TABLE library_jobs ADD COLUMN rejected_at TEXT"),
        (
            26,
            "ALTER TABLE library_jobs ADD COLUMN next_step_due_at TEXT",
        ),
        (
            27,
            "ALTER TABLE library_jobs ADD COLUMN interview_stage TEXT",
        ),
        # Sprint 3: pipeline fetch automation rules + blocker queue. The
        # tables also live in _JOB_LIBRARY_SCHEMA (fresh databases), so these
        # CREATE IF NOT EXISTS migrations are no-ops there and only create the
        # tables on databases predating Sprint 3.
        (
            28,
            "CREATE TABLE IF NOT EXISTS automation_rules ("
            "rule_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, "
            "rule_type TEXT NOT NULL, value TEXT NOT NULL, label TEXT, "
            "enabled INTEGER NOT NULL DEFAULT 1, "
            "created_at REAL NOT NULL, updated_at REAL NOT NULL)",
        ),
        (
            30,
            "CREATE TABLE IF NOT EXISTS application_snapshots ("
            "snapshot_id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "tenant_id TEXT NOT NULL, job_id TEXT NOT NULL, "
            "version_index INTEGER NOT NULL, "
            "final_draft TEXT NOT NULL, match_score REAL, "
            "master_resume_id TEXT, applied_at TEXT NOT NULL, "
            "created_at REAL NOT NULL, "
            "UNIQUE(tenant_id, job_id, version_index)); "
            "CREATE INDEX IF NOT EXISTS idx_application_snapshots_job "
            "ON application_snapshots(tenant_id, job_id, created_at DESC)",
        ),
        (
            35,
            "ALTER TABLE library_jobs ADD COLUMN "
            "match_stale INTEGER NOT NULL DEFAULT 0",
        ),
        (37, "ALTER TABLE library_jobs ADD COLUMN match_score_detail_json TEXT"),
        (38, "ALTER TABLE library_jobs ADD COLUMN match_reason TEXT"),
        (39, "ALTER TABLE library_jobs ADD COLUMN match_updated_at REAL"),
        # Phase 3 (2026-08-30): durable failure reason so a failed alignment
        # stays diagnosable after the in-memory registry restarts. Version 42
        # (40/41 were used by removed refresh/reminder migrations already
        # applied to existing databases).
        (
            42,
            "ALTER TABLE library_jobs ADD COLUMN last_alignment_error TEXT",
        ),
        # 43: 对齐质量度量（采纳率）+ 投递结果归因（验证对齐是否有效的
        # 闭环数据）。metrics 按 tenant+日聚合，模仿 llm_daily_usage 的
        # 原子 upsert 模式；归因枚举见 APPLICATION_RESULTS。
        (
            43,
            "CREATE TABLE IF NOT EXISTS alignment_metrics ("
            "tenant_id TEXT NOT NULL, metric_date TEXT NOT NULL, "
            "runs INTEGER NOT NULL DEFAULT 0, saves INTEGER NOT NULL DEFAULT 0, "
            "diffs_total INTEGER NOT NULL DEFAULT 0, "
            "diffs_accepted INTEGER NOT NULL DEFAULT 0, "
            "updated_at REAL NOT NULL, PRIMARY KEY (tenant_id, metric_date)); "
            "ALTER TABLE library_jobs ADD COLUMN application_result TEXT;",
        ),
        # 44: 岗位截止日期（校招生死线）。DATE 文本列，clear-on-empty 与
        # next_step_due_at 一致；复盘页与看板「近 7 天截止」筛选消费。
        (
            44,
            "ALTER TABLE library_jobs ADD COLUMN deadline TEXT;",
        ),
        # 45（#111 / ADR-0041 决定 5）：usable_diffs 计数——noop 过滤与 #74
        # 门禁之后的有效 diff 数（无新状态）。驾驶舱「完成对齐」分子只数
        # usable≥1；有缺口 usable=0 的分型（failed + no_output）由调用方
        # 写前决策。存量按 diffs_json 长度回填（#110 实测：现库零-diff
        # succeeded 全属无缺口型，回填不改变其徽章语义）。
        (
            45,
            "ALTER TABLE library_jobs ADD COLUMN usable_diffs INTEGER "
            "NOT NULL DEFAULT 0; "
            "UPDATE library_jobs "
            "SET usable_diffs = json_array_length(diffs_json);",
        ),
        # 46（#167）：持久化用户可理解的终态分类。alignment_status 仍只有
        # succeeded/failed；no_output: 机读前缀也保持原契约，本列只区分
        # no_safe_rewrite / model_failed / no_gap。
        (
            46,
            "ALTER TABLE library_jobs ADD COLUMN alignment_reason TEXT",
        ),
        # 47（ADR-0065）：简历×岗位排序的两张向量表。DDL 与 vector_index.py
        # 共用同一个常量（单一事实源），老库在启动时升级、新库由
        # VectorIndex 首次使用时幂等自建。5k 条阈值见 ADR-0065 决定 7。
        (47, VECTOR_TABLES_SQL),
        # 48（ADR-0066）：定稿版本化。每次保存定稿写一行历史（含 sha256），
        # library_jobs.final_draft* 退化为「当前投影」；回滚=追加新版本。
        # 存量按当前定稿回填一行（SQL 无法算哈希，sha256 留空，导出时现算）。
        (
            48,
            "CREATE TABLE IF NOT EXISTS final_draft_versions ("
            " version_id TEXT PRIMARY KEY,"
            " tenant_id TEXT NOT NULL,"
            " job_id TEXT NOT NULL,"
            " version INTEGER NOT NULL,"
            " draft TEXT NOT NULL,"
            " accepted_diff_ids_json TEXT NOT NULL DEFAULT '[]',"
            " model TEXT,"
            " prompt_version TEXT,"
            " sha256 TEXT NOT NULL DEFAULT '',"
            " source TEXT NOT NULL DEFAULT 'save',"
            " source_version INTEGER,"
            " created_at REAL NOT NULL,"
            " UNIQUE (job_id, version)"
            ");"
            "CREATE INDEX IF NOT EXISTS idx_final_draft_versions_job"
            " ON final_draft_versions (tenant_id, job_id, version);"
            "INSERT OR IGNORE INTO final_draft_versions ("
            " version_id, tenant_id, job_id, version, draft,"
            " accepted_diff_ids_json, model, prompt_version, sha256,"
            " source, source_version, created_at"
            ") SELECT lower(hex(randomblob(16))), tenant_id, job_id,"
            " final_draft_version, final_draft, '[]', model, prompt_version,"
            " '', 'backfill', NULL,"
            " COALESCE(final_draft_updated_at, updated_at, 0)"
            " FROM library_jobs"
            " WHERE final_draft IS NOT NULL"
            " AND length(trim(final_draft)) > 0"
            " AND final_draft_version > 0;",
        ),
        # 49（ADR-0067）：投递主线。job_applications 成为投递的唯一事实源
        # （绑定定稿版本 + sha + 渠道 + 结果）；library_jobs.applied_at/status
        # 退化为投影。存量从 applied_at 回填，状态按中英文别名归一。
        (
            49,
            "CREATE TABLE IF NOT EXISTS job_applications ("
            " application_id TEXT PRIMARY KEY,"
            " tenant_id TEXT NOT NULL,"
            " job_id TEXT NOT NULL,"
            " version_id TEXT,"
            " final_draft_version INTEGER NOT NULL DEFAULT 0,"
            " draft_sha256 TEXT NOT NULL DEFAULT '',"
            " channel TEXT NOT NULL DEFAULT '',"
            " applied_at TEXT NOT NULL,"
            " status TEXT NOT NULL DEFAULT 'applied',"
            " outcome_at TEXT,"
            " notes TEXT NOT NULL DEFAULT '',"
            " created_at REAL NOT NULL,"
            " updated_at REAL NOT NULL,"
            " UNIQUE (tenant_id, job_id)"
            ");"
            "CREATE INDEX IF NOT EXISTS idx_job_applications_tenant"
            " ON job_applications (tenant_id, applied_at);"
            "INSERT OR IGNORE INTO job_applications ("
            " application_id, tenant_id, job_id, version_id, final_draft_version,"
            " draft_sha256, channel, applied_at, status, outcome_at, notes,"
            " created_at, updated_at"
            ") SELECT lower(hex(randomblob(16))), tenant_id, job_id, NULL,"
            " final_draft_version, '', '', applied_at,"
            " CASE"
            " WHEN status IN ('interview', '面试中') THEN 'interview'"
            " WHEN status IN ('offer', '已拿Offer') THEN 'offer'"
            " WHEN status IN ('withdrawn', '放弃') THEN 'withdrawn'"
            " ELSE 'applied' END,"
            " NULL, '', COALESCE(updated_at, 0), COALESCE(updated_at, 0)"
            " FROM library_jobs"
            " WHERE applied_at IS NOT NULL AND trim(applied_at) != '';",
        ),
        # 50（B8-F）：建议「跳过」持久化。工作台此前只在前端加 class，
        # 刷新/重进会话后建议全部回来。本列按 job 存已跳过 diff_id 的
        # 有序去重 JSON 数组；旧库升级后默认空。
        (
            50,
            "ALTER TABLE library_jobs ADD COLUMN "
            "rejected_diff_ids_json TEXT NOT NULL DEFAULT '[]'",
        ),
        # 51（RA-RESUME-LIB-1）：工作台钉住运行时的主简历版本。旧任务行
        # 保持 NULL，采纳时回退为当前版本并写回指针。
        (
            51,
            "ALTER TABLE library_jobs ADD COLUMN "
            "workbench_resume_version INTEGER",
        ),
    )

    def validate_status(self, status: str) -> str:
        """Return a validated stored status value for the kanban model."""
        return _validate_status(status)

    def _apply_migrations(self, conn: sqlite3.Connection) -> None:
        super()._apply_migrations(conn)
        self._reconcile_url_dedupe_keys(conn)

    def _reconcile_url_dedupe_keys(self, conn: sqlite3.Connection) -> None:
        """Re-key legacy URL rows after the query/fragment dedupe fix.

        Before 2026-09-24 ``_normalize_source_url`` stripped everything after
        ``?``/``#``, so distinct postings on one careers site shared a key and
        later ingests were rejected as duplicates. Recompute each URL row's
        key from its own ``source_url``; a row whose new key collides with an
        existing row is left alone (the already-merged data cannot be
        reconstructed here). Idempotent: rows whose key already matches are
        skipped without a write.
        """
        rows = conn.execute(
            "SELECT job_id, source_url, dedupe_key FROM library_jobs"
            " WHERE source_type = 'url' AND source_url IS NOT NULL"
        ).fetchall()
        for row in rows:
            normalized = _normalize_source_url(row["source_url"])
            if not normalized:
                continue
            key = "url:" + normalized
            if key == row["dedupe_key"]:
                continue
            try:
                conn.execute(
                    "UPDATE library_jobs SET dedupe_key = ? WHERE job_id = ?",
                    (key, row["job_id"]),
                )
            except sqlite3.IntegrityError:
                continue

    def _current_resume_version(
        self, tenant_id: str, resume_id: str
    ) -> int | None:
        """Return the master resume version pinned at run start, if any."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'master_resumes'"
                ).fetchone()
                if exists is None:
                    return None
                row = conn.execute(
                    "SELECT current_version FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                return int(row["current_version"]) if row else None

    def create_job(
        self,
        tenant_id: str,
        title: str | None = None,
        jd_text: str | None = None,
        company: str | None = None,
        location: str | None = None,
        salary_min: float | None = None,
        salary_max: float | None = None,
        salary_currency: str = "CNY",
        source_type: str = "paste",
        source_url: str | None = None,
        job_function: str | None = None,
        seniority: str | None = None,
        tech_tags: list[str] | None = None,
        status: str = "draft",
        classification_pending: int = 0,
        final_draft: str | None = None,
        final_draft_updated_at: float | None = None,
        final_draft_version: int | None = None,
        posting_date: str | None = None,
        applied_at: str | None = None,
        next_step: str | None = None,
        notes: str | None = None,
        offer_at: str | None = None,
        rejected_at: str | None = None,
        next_step_due_at: str | None = None,
        interview_stage: str | None = None,
        jd_profile: dict[str, Any] | None = None,
        gap_report: dict[str, Any] | None = None,
        match_score: float | None = None,
        alignment_status: str = "idle",
        diffs: list[dict[str, Any]] | None = None,
        invalid_diffs: list[dict[str, Any]] | None = None,
        draft: str | None = None,
        eval_score: dict[str, Any] | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        generated_at: float | None = None,
        dedupe_key: str | None = None,
        prefer_identity: bool = False,
        allow_duplicate: bool = False,
        allowed_job_functions: Sequence[str] | None = None,
        allowed_seniorities: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        """Create one library job, rejecting tenant-scoped duplicates."""
        text = (jd_text or "").strip()
        if not text:
            raise UserStoreError("Job description text is required")
        functions = _effective_choices(JOB_FUNCTIONS, allowed_job_functions)
        seniorities = _effective_choices(SENIORITIES, allowed_seniorities)
        if job_function is not None and job_function not in functions:
            raise UserStoreError(f"Invalid job_function: {job_function}")
        if seniority is not None and seniority not in seniorities:
            raise UserStoreError(f"Invalid seniority: {seniority}")
        status = canonical_status(_validate_status(status))
        if classification_pending not in (0, 1):
            raise UserStoreError(
                "classification_pending must be 0 or 1"
            )
        if final_draft is not None and not final_draft.strip():
            raise UserStoreError("Final draft cannot be empty")
        if final_draft is not None:
            if final_draft_updated_at is None:
                final_draft_updated_at = time.time()
            if final_draft_version is None:
                final_draft_version = 1
        else:
            final_draft_version = 0
        if alignment_status not in (
            "idle",
            "queued",
            "running",
            "succeeded",
            "failed",
        ):
            raise UserStoreError(f"Invalid alignment_status: {alignment_status}")

        if dedupe_key is None:
            dedupe_key = _dedupe_key_for(source_type, source_url, text)
        else:
            dedupe_key = dedupe_key.strip()
        # A posting captured twice through different channels (URL row plus
        # pasted row, or a rewritten JD body under the same identity) must
        # resolve to its first row, so every dedupe candidate is tested
        # before the insert; the UNIQUE index below stays the last guard.
        if not allow_duplicate and (
            self.find_duplicate(
                tenant_id,
                source_url=source_url,
                text=text,
                company=company,
                title=title,
                location=location,
                extra_key=dedupe_key,
                prefer_identity=prefer_identity,
            )
            is not None
        ):
            raise UserStoreError("Duplicate job already exists")
        job_id = uuid.uuid4().hex
        now = time.time()
        tags = self._normalize_tags(tech_tags)
        with self._lock:
            self._ensure_initialized()
            try:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO library_jobs ("
                        "job_id, tenant_id, title, jd_text, company, "
                        "location, "
                        "salary_min, salary_max, salary_currency, "
                        "source_type, "
                        "source_url, job_function, seniority, tech_tags, "
                        "status, "
                        "classification_pending, final_draft, "
                        "final_draft_updated_at, final_draft_version, "
                        "posting_date, applied_at, next_step, notes, "
                        "offer_at, rejected_at, next_step_due_at, "
                        "interview_stage, jd_profile_json, "
                        "gap_report_json, match_score, alignment_status, "
                        "diffs_json, invalid_diffs_json, draft, "
                        "eval_score_json, model, prompt_version, "
                        "generated_at, dedupe_key, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                        "?, "
                        "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                        "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            job_id,
                            tenant_id,
                            (title or "未命名岗位").strip() or "未命名岗位",
                            text,
                            company,
                            location,
                            salary_min,
                            salary_max,
                            salary_currency or "CNY",
                            source_type,
                            source_url,
                            job_function,
                            seniority,
                            json.dumps(tags, ensure_ascii=False),
                            status,
                            classification_pending,
                            final_draft,
                            final_draft_updated_at,
                            final_draft_version,
                            posting_date,
                            applied_at,
                            next_step,
                            notes,
                            offer_at,
                            rejected_at,
                            next_step_due_at,
                            interview_stage,
                            json.dumps(jd_profile, ensure_ascii=False)
                            if jd_profile is not None
                            else None,
                            json.dumps(gap_report, ensure_ascii=False)
                            if gap_report is not None
                            else None,
                            match_score,
                            alignment_status,
                            json.dumps(diffs or [], ensure_ascii=False),
                            json.dumps(invalid_diffs or [], ensure_ascii=False),
                            draft,
                            json.dumps(eval_score, ensure_ascii=False)
                            if eval_score is not None
                            else None,
                            model,
                            prompt_version,
                            generated_at,
                            dedupe_key,
                            now,
                            now,
                        ),
                    )
            except sqlite3.IntegrityError as exc:
                raise UserStoreError("Duplicate job already exists") from exc
        return self.get_job(tenant_id, job_id)

    def find_duplicate_hints(
        self,
        tenant_id: str,
        *,
        source_url: str | None = None,
        company: str | None = None,
        title: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Return existing jobs that look like the same posting (RA-INTAKE-1).

        Capture confirmation only *hints* at duplicates ("open existing" vs
        "create anyway"); it never auto-merges or overwrites. A match is
        either the normalized source URL or the normalized company + title.
        """
        normalized_url = _normalize_source_url(source_url or "")
        identity = _company_title_key(company, title)
        if not normalized_url and not identity:
            return []
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM library_jobs WHERE tenant_id = ? "
                    "ORDER BY created_at ASC",
                    (tenant_id,),
                ).fetchall()
        hints: list[dict[str, Any]] = []
        for row in rows:
            matched = ""
            if (
                normalized_url
                and row["source_url"]
                and _normalize_source_url(row["source_url"]) == normalized_url
            ):
                matched = "url"
            elif identity and _company_title_key(
                row["company"], row["title"]
            ) == identity:
                matched = "company_title"
            if not matched:
                continue
            hints.append(
                {
                    "job_id": row["job_id"],
                    "title": row["title"],
                    "company": row["company"],
                    "location": row["location"],
                    "matched": matched,
                }
            )
            if len(hints) >= max(1, int(limit)):
                break
        return hints

    def get_job(
        self, tenant_id: str, job_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM library_jobs "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                return self._row_to_library_job(row) if row else None

    def reject_job_diffs(
        self, tenant_id: str, job_id: str, diff_ids: Sequence[str]
    ) -> Optional[dict[str, Any]]:
        """Union ``diff_ids`` into a job's skipped set (idempotent).

        Only ids present in the job's current ``diffs`` are accepted; unknown
        ids are ignored. A diff already recorded in the latest saved final
        draft's ``accepted_diff_ids`` can never be marked skipped — it is
        returned in ``accepted_conflict_ids`` and the stored set is left
        untouched, so the caller can answer 409. Returns ``None`` when the
        job does not exist for this tenant.
        """
        requested = {str(item) for item in (diff_ids or []) if str(item)}
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT diffs_json, rejected_diff_ids_json "
                    "FROM library_jobs WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                if row is None:
                    return None
                try:
                    diffs = json.loads(row["diffs_json"] or "[]")
                except (TypeError, ValueError):
                    diffs = []
                known_ids = {
                    str(diff.get("diff_id"))
                    for diff in diffs
                    if isinstance(diff, dict) and diff.get("diff_id")
                }
                requested &= known_ids
                version = conn.execute(
                    "SELECT accepted_diff_ids_json FROM final_draft_versions"
                    " WHERE tenant_id = ? AND job_id = ?"
                    " ORDER BY version DESC LIMIT 1",
                    (tenant_id, job_id),
                ).fetchone()
                accepted = set(
                    _parse_diff_id_list(
                        version["accepted_diff_ids_json"] if version else None
                    )
                )
                conflicts = sorted(requested & accepted)
                current = _parse_diff_id_list(row["rejected_diff_ids_json"])
                if conflicts:
                    return {
                        "rejected_diff_ids": current,
                        "accepted_conflict_ids": conflicts,
                    }
                merged = sorted(set(current) | requested)
                if merged != current:
                    conn.execute(
                        "UPDATE library_jobs SET rejected_diff_ids_json = ?, "
                        "updated_at = ? WHERE job_id = ? AND tenant_id = ?",
                        (
                            json.dumps(merged, ensure_ascii=False),
                            time.time(),
                            job_id,
                            tenant_id,
                        ),
                    )
                return {
                    "rejected_diff_ids": merged,
                    "accepted_conflict_ids": [],
                }

    def find_by_dedupe_key(
        self, tenant_id: str, dedupe_key: str
    ) -> Optional[dict[str, Any]]:
        """Return the tenant-scoped job that owns a dedupe key."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM library_jobs "
                    "WHERE tenant_id = ? AND dedupe_key = ? "
                    "ORDER BY created_at ASC LIMIT 1",
                    (tenant_id, dedupe_key),
                ).fetchone()
                return self._row_to_library_job(row) if row else None

    def find_duplicate(
        self,
        tenant_id: str,
        *,
        source_url: str | None,
        text: str | None,
        company: str | None = None,
        title: str | None = None,
        location: str | None = None,
        extra_key: str | None = None,
        prefer_identity: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Return the oldest job matching any dedupe candidate, else None.

        One scan tests the normalized-URL, JD-text, and guarded identity
        candidates together, so a posting captured twice through different
        channels still resolves to its first row. Row counts are personal
        scale (hundreds to low thousands); the scan mirrors the existing
        ``list_job_identity_keys`` / ``find_job_by_application_source``
        full-scan precedent.
        The text candidate hashes each stored body on the fly, so a row
        stored under a URL key still catches an identical pasted body.
        ``prefer_identity`` drops the URL candidate for shared employer
        landing pages; the explicit job-table identity/text still dedupe a
        genuine repeat without collapsing sibling postings.
        """
        url_key = (
            ""
            if prefer_identity
            else "url:" + _normalize_source_url(source_url or "")
        )
        text_key = (
            _text_dedupe_key(text) if (text or "").strip() else ""
        )
        identity = (
            _job_identity_key(company, title, location)
            if (company or "").strip() and (title or "").strip()
            else None
        )
        if not (url_key != "url:" or text_key or identity or extra_key):
            return None
        candidate_keys = {key for key in (url_key, text_key, extra_key) if key}
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM library_jobs WHERE tenant_id = ? "
                    "ORDER BY created_at ASC",
                    (tenant_id,),
                ).fetchall()
        for row in rows:
            if row["dedupe_key"] in candidate_keys:
                return self._row_to_library_job(row)
            if url_key != "url:" and row["source_url"] and (
                _normalize_source_url(row["source_url"]) == url_key[4:]
            ):
                return self._row_to_library_job(row)
            if text_key and _text_dedupe_key(row["jd_text"] or "") == text_key:
                return self._row_to_library_job(row)
            if identity and _job_identity_key(
                row["company"], row["title"], row["location"]
            ) == identity:
                return self._row_to_library_job(row)
        return None

    def list_job_identity_keys(self, tenant_id: str) -> set[str]:
        """Return normalized company/title/location keys for the tenant.

        Used by the job-table sync to recognize a posting whose JD body was
        rewritten after it was first imported (its dedupe key changed, its
        identity did not).
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT company, title, location FROM library_jobs "
                    "WHERE tenant_id = ?",
                    (tenant_id,),
                ).fetchall()
        return {
            _job_identity_key(row["company"], row["title"], row["location"])
            for row in rows
        }

    def find_job_by_application_source(
        self,
        tenant_id: str,
        jd_url: str | None = None,
        jd_text: str | None = None,
    ) -> Optional[dict[str, Any]]:
        """Return the library job matching an application's JD source (G6).

        Matches by normalized source URL first, then by the tenant-scoped
        dedupe key of the JD text. Returns the oldest match; None when no
        library job corresponds to this application.
        """
        url = (jd_url or "").strip()
        text = (jd_text or "").strip()
        if not url and not text:
            return None
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT job_id, source_url, dedupe_key "
                    "FROM library_jobs WHERE tenant_id = ? "
                    "ORDER BY created_at ASC",
                    (tenant_id,),
                ).fetchall()
        if url:
            normalized_url = _normalize_source_url(url)
            for row in rows:
                if row["source_url"] and (
                    _normalize_source_url(row["source_url"]) == normalized_url
                ):
                    return self.get_job(tenant_id, row["job_id"])
        if text:
            key = _text_dedupe_key(text)
            for row in rows:
                if row["dedupe_key"] == key:
                    return self.get_job(tenant_id, row["job_id"])
        return None

    def append_application_snapshot(
        self,
        tenant_id: str,
        job_id: str,
        *,
        final_draft: str | None = None,
        match_score: float | None = None,
        master_resume_id: str | None = None,
        applied_at: str | None = None,
        created_at: float | None = None,
    ) -> Optional[dict[str, Any]]:
        """Append an immutable applied-draft snapshot for one job.

        ``version_index`` continues 1, 2, 3... within a job. Missing jobs
        and empty drafts return None without creating a row.
        """
        if not final_draft or not final_draft.strip():
            return None
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT final_draft, match_score, workbench_resume_id, "
                    "applied_at FROM library_jobs "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                if row is None:
                    return None
                if match_score is None:
                    match_score = row["match_score"]
                if master_resume_id is None:
                    master_resume_id = row["workbench_resume_id"]
                if not applied_at:
                    applied_at = row["applied_at"] or time.strftime(
                        "%Y-%m-%d"
                    )
                snapshot = self._insert_application_snapshot(
                    conn,
                    tenant_id,
                    job_id,
                    final_draft=final_draft or row["final_draft"],
                    match_score=match_score,
                    master_resume_id=master_resume_id,
                    applied_at=applied_at,
                    created_at=created_at,
                )
                return snapshot

    def list_application_snapshots(
        self, tenant_id: str, job_id: str
    ) -> list[dict[str, Any]]:
        """Return a job's immutable applied-draft snapshots, newest first."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM application_snapshots "
                    "WHERE tenant_id = ? AND job_id = ? "
                    "ORDER BY created_at DESC, version_index DESC",
                    (tenant_id, job_id),
                ).fetchall()
                return [self._row_to_snapshot(row) for row in rows]

    def get_application_snapshot(
        self, tenant_id: str, snapshot_id: int
    ) -> Optional[dict[str, Any]]:
        """Return one immutable applied-draft snapshot."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM application_snapshots "
                    "WHERE tenant_id = ? AND snapshot_id = ?",
                    (tenant_id, snapshot_id),
                ).fetchone()
                return self._row_to_snapshot(row) if row else None

    @staticmethod
    def _insert_application_snapshot(
        conn,
        tenant_id: str,
        job_id: str,
        *,
        final_draft: str,
        match_score: float | None,
        master_resume_id: str | None,
        applied_at: str,
        created_at: float | None = None,
    ) -> Optional[dict[str, Any]]:
        """Insert the next snapshot version inside an existing transaction."""
        if not final_draft or not final_draft.strip():
            return None
        if not applied_at:
            applied_at = time.strftime("%Y-%m-%d")
        created_at = time.time() if created_at is None else created_at
        version_row = conn.execute(
            "SELECT COALESCE(MAX(version_index), 0) + 1 AS next_version "
            "FROM application_snapshots "
            "WHERE tenant_id = ? AND job_id = ?",
            (tenant_id, job_id),
        ).fetchone()
        version_index = int(version_row["next_version"])
        cursor = conn.execute(
            "INSERT INTO application_snapshots ("
            "tenant_id, job_id, version_index, final_draft, "
            "match_score, master_resume_id, applied_at, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                tenant_id,
                job_id,
                version_index,
                final_draft,
                match_score,
                master_resume_id,
                applied_at,
                created_at,
            ),
        )
        return {
            "snapshot_id": cursor.lastrowid,
            "tenant_id": tenant_id,
            "job_id": job_id,
            "version_index": version_index,
            "final_draft": final_draft,
            "match_score": match_score,
            "master_resume_id": master_resume_id,
            "applied_at": applied_at,
            "created_at": created_at,
        }

    @staticmethod
    def _row_to_snapshot(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "snapshot_id": row["snapshot_id"],
            "tenant_id": row["tenant_id"],
            "job_id": row["job_id"],
            "version_index": row["version_index"],
            "final_draft": row["final_draft"],
            "match_score": row["match_score"],
            "master_resume_id": row["master_resume_id"],
            "applied_at": row["applied_at"],
            "created_at": row["created_at"],
        }

    def pinned_resume_ids(self, tenant_id: str) -> set[str]:
        """Distinct workbench_resume_ids referenced by this tenant's jobs.

        「使用中」徽标（B7 遗留）的事实来源：简历被岗位钉住即在用。
        单条 DISTINCT 查询，列表页每次渲染只调一次。
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT DISTINCT workbench_resume_id FROM library_jobs "
                    "WHERE tenant_id = ? AND workbench_resume_id IS NOT NULL "
                    "AND workbench_resume_id != ''",
                    (tenant_id,),
                ).fetchall()
                return {row["workbench_resume_id"] for row in rows}

    def list_jobs(
        self,
        tenant_id: str,
        job_function: str | None = None,
        seniority: str | None = None,
        status: str | None = None,
        search: str | None = None,
        limit: int | None = None,
        offset: int = 0,
        sort: str = "updated_at_desc",
        advance: str | None = None,
    ) -> list[dict[str, Any]]:
        sort = sort or "updated_at_desc"
        if sort not in {
            "updated_at_desc",
            "updated_at_asc",
            "match_score_desc",
            "match_score_asc",
        }:
            raise UserStoreError(f"Invalid sort: {sort}")
        if advance and advance != "all" and advance not in ADVANCE_BUCKETS:
            raise UserStoreError(f"Invalid advance bucket: {advance}")
        order_by = {
            "updated_at_desc": "updated_at DESC",
            "updated_at_asc": "updated_at ASC",
            "match_score_desc": "match_score IS NULL, match_score DESC",
            "match_score_asc": "match_score ASC",
        }[sort]
        conditions = ["tenant_id = ?"]
        values: list[Any] = [tenant_id]
        if job_function:
            conditions.append("job_function = ?")
            values.append(job_function)
        if seniority:
            conditions.append("seniority = ?")
            values.append(seniority)
        if status:
            status_values = _status_filter_values(status)
            placeholders = ", ".join("?" for _ in status_values)
            conditions.append(f"status IN ({placeholders})")
            values.extend(status_values)
        if search and search.strip():
            conditions.append(
                "(title LIKE ? OR company LIKE ? OR location LIKE ? "
                "OR jd_text LIKE ?)"
            )
            pattern = f"%{search.strip()}%"
            values.extend([pattern, pattern, pattern, pattern])
        # Applied before LIMIT/OFFSET so a lane can page past the first page
        # without the client having to load the whole library.
        if advance and advance != "all":
            conditions.append(_ADVANCE_SQL_CONDITIONS[advance])
        sql = (
            "SELECT * FROM library_jobs WHERE "
            + " AND ".join(conditions)
            + f" ORDER BY {order_by}"
        )
        if limit is not None:
            sql += f" LIMIT {int(limit)} OFFSET {int(offset)}"
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(sql, values).fetchall()
                return [self._row_to_library_job(row) for row in rows]

    def advance_counts(self, tenant_id: str) -> dict[str, int]:
        """Return the 「待推进」 lane counts for one tenant.

        Counts are always library-wide (they ignore every other filter) so the
        lane strip can show a stable total while the list shows the filtered
        subset. ``unclassified`` is the honest remainder: every row in **no**
        lane. That covers rows without a JD body (they must stay out of
        「未预分析」 so the bulk sweep can drain it) *and* finished rows with
        nothing to act on (``succeeded`` with zero usable diffs). Hence
        ``sum(five lanes) + unclassified == library total`` always holds.
        """
        not_in_any_lane = " AND ".join(
            f"NOT ({_ADVANCE_SQL_CONDITIONS[bucket]})"
            for bucket in ADVANCE_BUCKETS
        )
        selects = ", ".join(
            f"SUM(CASE WHEN {_ADVANCE_SQL_CONDITIONS[bucket]} THEN 1 ELSE 0 END)"
            for bucket in ADVANCE_BUCKETS
        )
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    f"SELECT {selects}, "
                    f"SUM(CASE WHEN {not_in_any_lane} THEN 1 ELSE 0 END) "
                    "FROM library_jobs WHERE tenant_id = ?",
                    (tenant_id,),
                ).fetchone()
        values = [int(value or 0) for value in row]
        counts = dict(zip(ADVANCE_BUCKETS, values))
        counts["unclassified"] = values[-1]
        return counts

    def list_dashboard_jobs(
        self, tenant_id: str
    ) -> list[dict[str, Any]]:
        """Return a lean per-job projection for dashboard aggregation.

        The dashboard only needs status, historical pipeline timestamps,
        follow-up due dates, alignment state, and the JD profile's must-have
        skills. This avoids loading ``jd_text``/drafts/diffs for every library
        row, which would be wasteful for large libraries (100k+ entities).
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT job_id, title, company, status, jd_profile_json, "
                    "gap_report_json, alignment_status, alignment_reason, "
                    "last_alignment_error, usable_diffs, applied_at, offer_at, "
                    "next_step_due_at, updated_at, final_draft_version, "
                    "match_score, classification_pending, "
                    f"({_HAS_JD_SQL}) AS has_jd_body "
                    "FROM library_jobs WHERE tenant_id = ? "
                    "ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
        dashboard: list[dict[str, Any]] = []
        for row in rows:
            alignment_status = row["alignment_status"] or "idle"
            usable_diffs = int(row["usable_diffs"] or 0)
            gap_report = _parse_gap_report(row["gap_report_json"])
            dashboard.append({
                "job_id": row["job_id"],
                "title": row["title"],
                "company": row["company"],
                "status": row["status"],
                "status_canonical": canonical_status(row["status"]),
                "jd_profile": (
                    json.loads(row["jd_profile_json"])
                    if row["jd_profile_json"]
                    else None
                ),
                "alignment_status": alignment_status,
                # B7-F: dashboard 完成率分子必须能在全库投影上直接聚合，
                # 不能靠前端再取一页 /api/jobs?limit=500 重算。
                "usable_diffs": usable_diffs,
                "alignment_reason": _derive_alignment_reason(
                    alignment_status,
                    row["alignment_reason"],
                    usable_diffs,
                    gap_report,
                ),
                "alignment_error": _human_alignment_error(
                    row["last_alignment_error"]
                ),
                "last_alignment_error": row["last_alignment_error"] or None,
                "applied_at": row["applied_at"] or None,
                "offer_at": row["offer_at"] or None,
                "next_step_due_at": row["next_step_due_at"] or None,
                "updated_at": row["updated_at"],
                "final_draft_version": int(row["final_draft_version"] or 0),
                "match_score": row["match_score"],
                "classification_pending": row["classification_pending"],
                "advance_bucket": advance_bucket({
                    "has_jd_body": bool(row["has_jd_body"]),
                    "alignment_status": alignment_status,
                    "usable_diffs": usable_diffs,
                    "final_draft_version": row["final_draft_version"],
                    "jd_profile": (
                        json.loads(row["jd_profile_json"])
                        if row["jd_profile_json"]
                        else None
                    ),
                    "classification_pending": row["classification_pending"],
                }),
            })
        return dashboard
    def update_job(
        self,
        tenant_id: str,
        job_id: str,
        title: str | None = None,
        jd_text: str | None = None,
        company: str | None = None,
        location: str | None = None,
        salary_min: float | None = None,
        salary_max: float | None = None,
        salary_currency: str | None = None,
        source_type: str | None = None,
        source_url: str | None = None,
        job_function: str | None = None,
        seniority: str | None = None,
        tech_tags: list[str] | None = None,
        status: str | None = None,
        classification_pending: int | None = None,
        final_draft: str | None = None,
        final_draft_updated_at: float | None = None,
        final_draft_version: int | None = None,
        posting_date: str | None = None,
        applied_at: str | None = None,
        next_step: str | None = None,
        notes: str | None = None,
        offer_at: str | None = None,
        rejected_at: str | None = None,
        next_step_due_at: str | None = None,
        interview_stage: str | None = None,
        match_stale: int | None = None,
        jd_profile: dict[str, Any] | None = None,
        gap_report: dict[str, Any] | None = None,
        match_score: float | None = None,
        match_score_detail: dict[str, Any] | None = None,
        match_reason: str | None = None,
        match_updated_at: float | None = None,
        alignment_status: str | None = None,
        alignment_reason: str | None = None,
        diffs: list[dict[str, Any]] | None = None,
        invalid_diffs: list[dict[str, Any]] | None = None,
        draft: str | None = None,
        eval_score: dict[str, Any] | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        generated_at: float | None = None,
        workbench_job_id: str | None = None,
        workbench_resume_id: str | None = None,
        workbench_resume_version: int | None = None,
        tailor_granularity: str | None = None,
        tailor_focus: str | None = None,
        custom_prompt: str | None = None,
        allowed_job_functions: Sequence[str] | None = None,
        allowed_seniorities: Sequence[str] | None = None,
        last_alignment_error: str | None = None,
        application_result: str | None = None,
        deadline: str | None = None,
        revive: bool = False,
    ) -> Optional[dict[str, Any]]:
        """Update editable fields. None-valued fields are left unchanged.

        Timeline fields (``applied_at``, ``next_step``, ``notes``,
        ``offer_at``, ``rejected_at``, ``next_step_due_at``,
        ``interview_stage``) follow the clear-on-empty contract: an empty
        string clears the stored value to NULL (U10), while None leaves it
        untouched.

        ``revive`` enables the explicit "重新打开" action: moving from a
        terminal status (offer/withdrawn/rejected) back to a non-terminal one
        while preserving terminal timestamps.
        """
        updates = _collect_job_update_fields(locals())
        if updates.get("alignment_status") in ("queued", "running"):
            updates["alignment_reason"] = ""
        elif (
            updates.get("alignment_status") == "failed"
            and not updates.get("alignment_reason")
        ):
            updates["alignment_reason"] = "model_failed"
        _validate_job_update(updates)
        if (
            updates.get("workbench_resume_id")
            and updates.get("workbench_resume_version") is None
        ):
            pinned_version = self._current_resume_version(
                tenant_id, updates["workbench_resume_id"]
            )
            if pinned_version is not None:
                updates["workbench_resume_version"] = pinned_version
        append_only_snapshot, snapshot_applied_at, lifecycle_found = (
            _resolve_job_update_lifecycle(
                self, tenant_id, job_id, updates, revive=revive
            )
        )
        if not lifecycle_found:
            return None
        sets, values = _build_job_update_assignments(
            self, updates, skip_status=append_only_snapshot
        )
        dedupe_fields = (
            updates.get("jd_text"),
            updates.get("source_type"),
            updates.get("source_url"),
        )
        if not self._persist_job_update(
            tenant_id,
            job_id,
            sets,
            values,
            recompute_dedupe=any(value is not None for value in dedupe_fields),
            jd_text=dedupe_fields[0],
            source_type=dedupe_fields[1],
            source_url=dedupe_fields[2],
            append_only_snapshot=append_only_snapshot,
            snapshot_applied_at=snapshot_applied_at,
            status=updates.get("status"),
        ):
            return None
        return self.get_job(tenant_id, job_id)

    def _persist_job_update(
        self,
        tenant_id: str,
        job_id: str,
        sets: list[str],
        values: list[Any],
        *,
        recompute_dedupe: bool,
        jd_text: str | None,
        source_type: str | None,
        source_url: str | None,
        append_only_snapshot: bool,
        snapshot_applied_at: str | None,
        status: str | None,
    ) -> bool:
        """Write one job update and any applied-snapshot row atomically."""
        should_snapshot = append_only_snapshot or (
            status is not None and canonical_status(status) == "applied"
        )
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT jd_text, source_type, source_url "
                    "FROM library_jobs "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                if recompute_dedupe:
                    effective_text = (
                        jd_text.strip()
                        if jd_text is not None
                        else current["jd_text"]
                    )
                    effective_type = (
                        source_type
                        if source_type is not None
                        else current["source_type"]
                    )
                    effective_url = (
                        source_url
                        if source_url is not None
                        else current["source_url"]
                    )
                    normalized_url = (
                        _normalize_source_url(effective_url)
                        if effective_type == "url" and effective_url
                        else ""
                    )
                    dedupe_key = (
                        "url:" + normalized_url
                        if normalized_url
                        else _text_dedupe_key(effective_text)
                    )
                    sets.append("dedupe_key = ?")
                    values.append(dedupe_key)
                values.extend([job_id, tenant_id])
                try:
                    cursor = conn.execute(
                        f"UPDATE library_jobs SET {', '.join(sets)} "
                        "WHERE job_id = ? AND tenant_id = ?",
                        values,
                    )
                except sqlite3.IntegrityError as exc:
                    raise UserStoreError(
                        "Duplicate job already exists"
                    ) from exc
                if cursor.rowcount == 0:
                    return False
                if should_snapshot:
                    snapshot_row = conn.execute(
                        "SELECT final_draft, match_score, "
                        "workbench_resume_id, applied_at "
                        "FROM library_jobs "
                        "WHERE job_id = ? AND tenant_id = ?",
                        (job_id, tenant_id),
                    ).fetchone()
                    if snapshot_row is not None and (
                        snapshot_row["final_draft"] or ""
                    ).strip():
                        self._insert_application_snapshot(
                            conn,
                            tenant_id,
                            job_id,
                            final_draft=snapshot_row["final_draft"],
                            match_score=snapshot_row["match_score"],
                            master_resume_id=snapshot_row[
                                "workbench_resume_id"
                            ],
                            applied_at=(
                                snapshot_applied_at
                                if append_only_snapshot
                                else (
                                    snapshot_row["applied_at"]
                                    or time.strftime("%Y-%m-%d")
                                )
                            ),
                        )
        return True

    @staticmethod
    def _bump_alignment_metrics(
        conn: sqlite3.Connection,
        tenant_id: str,
        runs: int = 0,
        saves: int = 0,
        diffs_total: int = 0,
        diffs_accepted: int = 0,
    ) -> None:
        """Atomically upsert today's alignment quality counters."""
        metric_date = time.strftime("%Y-%m-%d")
        conn.execute(
            "INSERT INTO alignment_metrics ("
            "tenant_id, metric_date, runs, saves, diffs_total, "
            "diffs_accepted, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(tenant_id, metric_date) DO UPDATE SET "
            "runs = runs + excluded.runs, "
            "saves = saves + excluded.saves, "
            "diffs_total = diffs_total + excluded.diffs_total, "
            "diffs_accepted = diffs_accepted + excluded.diffs_accepted, "
            "updated_at = excluded.updated_at",
            (
                tenant_id,
                metric_date,
                runs,
                saves,
                diffs_total,
                diffs_accepted,
                time.time(),
            ),
        )

    def record_alignment_run(self, tenant_id: str) -> None:
        """Count one alignment run that produced a result (metric A)."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                self._bump_alignment_metrics(conn, tenant_id, runs=1)

    def alignment_quality_summary(
        self, tenant_id: str, days: int = 7
    ) -> dict[str, Any]:
        """Aggregate the last ``days`` days of adoption metrics.

        ``adoption_ratio`` is accepted/total over saved drafts; None when no
        diffs were saved in the window (zero denominators are reported, not
        faked as 100%).
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT runs, saves, diffs_total, diffs_accepted "
                    "FROM alignment_metrics WHERE tenant_id = ? "
                    "AND metric_date >= ?",
                    (
                        tenant_id,
                        time.strftime(
                            "%Y-%m-%d", time.localtime(time.time() - days * 86400)
                        ),
                    ),
                ).fetchall()
        totals = {
            "runs": sum(int(r["runs"] or 0) for r in rows),
            "saves": sum(int(r["saves"] or 0) for r in rows),
            "diffs_total": sum(int(r["diffs_total"] or 0) for r in rows),
            "diffs_accepted": sum(int(r["diffs_accepted"] or 0) for r in rows),
        }
        totals["window_days"] = days
        totals["adoption_ratio"] = (
            round(totals["diffs_accepted"] / totals["diffs_total"], 3)
            if totals["diffs_total"]
            else None
        )
        return totals

    def save_final_draft(
        self,
        tenant_id: str,
        job_id: str,
        draft: str,
        accepted_diff_ids: list[str] | None = None,
        *,
        source: str = "save",
        source_version: int | None = None,
    ) -> Optional[dict[str, Any]]:
        """Persist a job's final draft and append an immutable version row.

        ADR-0066: library_jobs.final_draft* is the current projection; the
        authoritative history lives in final_draft_versions and is written in
        the same transaction, so the two can never disagree.
        """
        if not draft or not draft.strip():
            raise UserStoreError("Final draft cannot be empty")
        accepted_ids = sorted({str(item) for item in (accepted_diff_ids or [])})
        sha256 = self._final_draft_sha256(draft)
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT final_draft_version, diffs_json, model, prompt_version "
                    "FROM library_jobs WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                version = int(current["final_draft_version"] or 0) + 1
                accepted_set = set(accepted_ids)
                diffs = json.loads(current["diffs_json"] or "[]")
                changed = False
                for diff in diffs:
                    if (
                        diff.get("diff_id") in accepted_set
                        and diff.get("provenance_state") != "accepted"
                    ):
                        diff["provenance_state"] = "accepted"
                        changed = True
                # 采纳率埋点：save_final_draft 是唯一同时拿得到分子（accepted）
                # 与分母（diffs 总数）的持久化点；与定稿写入同事务。
                self._bump_alignment_metrics(
                    conn,
                    tenant_id,
                    saves=1,
                    diffs_total=len(diffs),
                    diffs_accepted=sum(
                        1 for diff in diffs
                        if diff.get("provenance_state") == "accepted"
                    ),
                )
                if changed:
                    conn.execute(
                        "UPDATE library_jobs SET diffs_json = ? "
                        "WHERE job_id = ? AND tenant_id = ?",
                        (
                            json.dumps(diffs, ensure_ascii=False),
                            job_id,
                            tenant_id,
                        ),
                    )
                now = time.time()
                version_id = uuid.uuid4().hex
                conn.execute(
                    "INSERT INTO final_draft_versions ("
                    " version_id, tenant_id, job_id, version, draft,"
                    " accepted_diff_ids_json, model, prompt_version, sha256,"
                    " source, source_version, created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        version_id, tenant_id, job_id, version, draft,
                        json.dumps(accepted_ids, ensure_ascii=False),
                        current["model"], current["prompt_version"],
                        sha256, source, source_version, now,
                    ),
                )
                conn.execute(
                    "UPDATE library_jobs SET final_draft = ?, "
                    "final_draft_updated_at = ?, final_draft_version = ?, "
                    "updated_at = ? "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (draft, now, version, now, job_id, tenant_id),
                )
        return {
            "draft": draft,
            "version": version,
            "version_id": version_id,
            "sha256": sha256,
            "accepted_diff_ids": accepted_ids,
            "updated_at": now,
        }

    @staticmethod
    def _final_draft_sha256(draft: str) -> str:
        return hashlib.sha256((draft or "").encode("utf-8")).hexdigest()

    @staticmethod
    def _final_draft_version_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        raw = item.pop("accepted_diff_ids_json", "[]") or "[]"
        try:
            item["accepted_diff_ids"] = json.loads(raw)
        except ValueError:
            item["accepted_diff_ids"] = []
        # 迁移 48 回填的存量行没有 sha（SQL 算不了哈希）：读到就现算，
        # 保证导出/P0 证据链对旧定稿同样可用。
        if not item.get("sha256") and item.get("draft"):
            item["sha256"] = JobLibraryStore._final_draft_sha256(item["draft"])
        return item

    def list_final_draft_versions(
        self, tenant_id: str, job_id: str
    ) -> list[dict[str, Any]]:
        """Return the version history for one job, oldest first (no drafts)."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT version_id, version, sha256, source, source_version,"
                    " created_at, length(draft) AS chars, accepted_diff_ids_json"
                    " FROM final_draft_versions"
                    " WHERE tenant_id = ? AND job_id = ? ORDER BY version",
                    (tenant_id, job_id),
                ).fetchall()
        return [self._final_draft_version_row(row) for row in rows]

    def get_final_draft_version(
        self, tenant_id: str, job_id: str, version: int
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM final_draft_versions"
                    " WHERE tenant_id = ? AND job_id = ? AND version = ?",
                    (tenant_id, job_id, version),
                ).fetchone()
        return self._final_draft_version_row(row) if row is not None else None

    def current_final_draft_version(
        self, tenant_id: str, job_id: str
    ) -> Optional[dict[str, Any]]:
        """Latest version row, or a read-only projection for pre-48 rows."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM final_draft_versions"
                    " WHERE tenant_id = ? AND job_id = ?"
                    " ORDER BY version DESC LIMIT 1",
                    (tenant_id, job_id),
                ).fetchone()
                if row is not None:
                    return self._final_draft_version_row(row)
                legacy = conn.execute(
                    "SELECT final_draft, final_draft_version, final_draft_updated_at,"
                    " model, prompt_version FROM library_jobs"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
        if legacy is None or not (legacy["final_draft"] or "").strip():
            return None
        draft = legacy["final_draft"]
        return {
            "version_id": None,
            "version": int(legacy["final_draft_version"] or 0),
            "draft": draft,
            "sha256": self._final_draft_sha256(draft),
            "accepted_diff_ids": [],
            "source": "projection",
            "source_version": None,
            "created_at": legacy["final_draft_updated_at"],
            "model": legacy["model"],
            "prompt_version": legacy["prompt_version"],
        }

    def rollback_final_draft(
        self, tenant_id: str, job_id: str, version: int
    ) -> Optional[dict[str, Any]]:
        """Restore an old version by appending it as a new version (no deletes)."""
        target = self.get_final_draft_version(tenant_id, job_id, version)
        if target is None:
            return None
        return self.save_final_draft(
            tenant_id,
            job_id,
            target["draft"],
            target.get("accepted_diff_ids") or [],
            source="rollback",
            source_version=version,
        )

    _APPLICATION_STATUSES = ("applied", "interview", "offer", "rejected", "withdrawn")
    _APPLICATION_STATUS_LABELS = {
        "applied": "已投递",
        "interview": "面试中",
        "offer": "已拿Offer",
        "rejected": "拒信",
        "withdrawn": "放弃",
    }

    @staticmethod
    def _application_row(row: sqlite3.Row) -> dict[str, Any]:
        return dict(row)

    @staticmethod
    def _today_string() -> str:
        return time.strftime("%Y-%m-%d", time.localtime())

    def get_job_application(
        self, tenant_id: str, job_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
        return self._application_row(row) if row is not None else None

    def application_funnel_counts(self, tenant_id: str) -> dict[str, int]:
        """ADR-0067/C: one-query funnel counters (jobs -> drafts -> 投递).

        B29-B (#161-A) only appends visibility counters; the original seven
        keys keep their exact semantics and values:
        - ``started``: aggregated ``alignment_metrics.runs`` — the only
          persisted alignment-run fact in this store. Each persisted run
          (including tailor-degraded ones) bumps ``runs`` by 1; there is no
          separate "queued/started" event table, so this is a runs aggregate.
        - ``reason_no_safe_rewrite`` / ``reason_model_failed`` /
          ``reason_no_gap``: counts over the persisted
          ``library_jobs.alignment_reason`` terminal classification.
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                def count(sql: str) -> int:
                    return int(conn.execute(sql, (tenant_id,)).fetchone()[0] or 0)

                jobs = count("SELECT COUNT(*) FROM library_jobs WHERE tenant_id = ?")
                aligned = count(
                    "SELECT COUNT(*) FROM library_jobs"
                    " WHERE tenant_id = ? AND alignment_status = 'succeeded'"
                )
                usable = count(
                    "SELECT COUNT(*) FROM library_jobs"
                    " WHERE tenant_id = ? AND usable_diffs >= 1"
                )
                drafts = count(
                    "SELECT COUNT(*) FROM library_jobs"
                    " WHERE tenant_id = ? AND final_draft_version > 0"
                )
                versions = count(
                    "SELECT COUNT(*) FROM final_draft_versions WHERE tenant_id = ?"
                )
                accepted = count(
                    "SELECT COALESCE(SUM(json_array_length(accepted_diff_ids_json)), 0)"
                    " FROM final_draft_versions WHERE tenant_id = ?"
                )
                applications = count(
                    "SELECT COUNT(*) FROM job_applications WHERE tenant_id = ?"
                )
                started = count(
                    "SELECT COALESCE(SUM(runs), 0) FROM alignment_metrics"
                    " WHERE tenant_id = ?"
                )
                reason_no_safe_rewrite = count(
                    "SELECT COUNT(*) FROM library_jobs"
                    " WHERE tenant_id = ?"
                    " AND alignment_reason = 'no_safe_rewrite'"
                )
                reason_model_failed = count(
                    "SELECT COUNT(*) FROM library_jobs"
                    " WHERE tenant_id = ?"
                    " AND alignment_reason = 'model_failed'"
                )
                reason_no_gap = count(
                    "SELECT COUNT(*) FROM library_jobs"
                    " WHERE tenant_id = ?"
                    " AND alignment_reason = 'no_gap'"
                )
        return {
            "jobs": jobs,
            "aligned": aligned,
            "usable": usable,
            "drafts": drafts,
            "versions": versions,
            "accepted_diffs": accepted,
            "applications": applications,
            "started": started,
            "reason_no_safe_rewrite": reason_no_safe_rewrite,
            "reason_model_failed": reason_model_failed,
            "reason_no_gap": reason_no_gap,
        }

    def list_job_applications(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT * FROM job_applications WHERE tenant_id = ?"
                    " ORDER BY applied_at DESC, updated_at DESC",
                    (tenant_id,),
                ).fetchall()
        return [self._application_row(row) for row in rows]

    def _application_evidence(
        self,
        conn: sqlite3.Connection,
        tenant_id: str,
        job_id: str,
        job: sqlite3.Row,
    ) -> tuple[str | None, int, str]:
        """Return the truthful ``(version_id, version, sha256)`` evidence pair.

        A job with no saved final draft records an unbound application
        ``(None, 0, "")`` — never a borrowed version or a fabricated hash.
        """
        draft = (job["final_draft"] or "").strip()
        version = conn.execute(
            "SELECT version_id, version, sha256 FROM final_draft_versions"
            " WHERE tenant_id = ? AND job_id = ?"
            " ORDER BY version DESC LIMIT 1",
            (tenant_id, job_id),
        ).fetchone()
        if version is not None:
            sha = (version["sha256"] or "") or (
                self._final_draft_sha256(draft) if draft else ""
            )
            return version["version_id"], int(version["version"]), sha
        if not draft:
            return None, 0, ""
        return (
            None,
            int(job["final_draft_version"] or 0),
            self._final_draft_sha256(draft),
        )

    def _sync_application_for_status(
        self,
        conn: sqlite3.Connection,
        tenant_id: str,
        job_id: str,
        job: sqlite3.Row,
        target_status: str,
    ) -> None:
        """Mirror one job status move into the application fact source.

        ``applied``/``interview``/``offer`` create the application when it is
        missing (a real delivery happened even without a saved draft);
        ``withdrawn`` and ``rejected`` only update an existing application, so
        a job that was never delivered cannot fabricate one.
        """
        target = canonical_status(target_status)
        if target not in ("applied", "interview", "offer", "withdrawn", "rejected"):
            return
        existing = conn.execute(
            "SELECT * FROM job_applications"
            " WHERE tenant_id = ? AND job_id = ?",
            (tenant_id, job_id),
        ).fetchone()
        now = time.time()
        if target in ("withdrawn", "rejected"):
            if existing is None:
                return
            conn.execute(
                "UPDATE job_applications SET status = ?,"
                " outcome_at = ?, updated_at = ?"
                " WHERE tenant_id = ? AND job_id = ?",
                (
                    target,
                    existing["outcome_at"] or self._today_string(),
                    now,
                    tenant_id,
                    job_id,
                ),
            )
            return
        version_id, draft_version, sha = self._application_evidence(
            conn, tenant_id, job_id, job
        )
        applied = (job["applied_at"] or "").strip() or self._today_string()
        if existing is None:
            status = target
            current = canonical_status(job["status"])
            if target == "applied" and current == "withdrawn":
                # A withdrawn job that never produced an application must not
                # grow one from a stale board move: there is no delivery fact.
                return
            if target == "applied" and current in ("interview", "offer"):
                # An applied re-record on an already-advanced job keeps the
                # application aligned with the job's real funnel stage.
                status = current
            outcome_at = (
                self._today_string()
                if status in ("interview", "offer")
                else None
            )
            conn.execute(
                "INSERT INTO job_applications ("
                " application_id, tenant_id, job_id, version_id,"
                " final_draft_version, draft_sha256, channel, applied_at,"
                " status, outcome_at, notes, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, '', ?, ?)",
                (
                    uuid.uuid4().hex, tenant_id, job_id, version_id,
                    draft_version, sha, applied, status, outcome_at,
                    now, now,
                ),
            )
            return
        # Refresh the evidence binding. Only an explicit outcome move rewrites
        # the application status; a plain 已投递 refresh leaves it untouched.
        assignments = [
            "version_id = ?",
            "final_draft_version = ?",
            "draft_sha256 = ?",
            "applied_at = ?",
            "updated_at = ?",
        ]
        params: list[Any] = [
            version_id,
            draft_version,
            sha,
            (existing["applied_at"] or "").strip() or applied,
            now,
        ]
        aligned_status = _aligned_application_status(
            existing["status"], job["status"]
        )
        if target in ("interview", "offer"):
            assignments.append("status = ?")
            params.append(target)
            assignments.append("outcome_at = ?")
            params.append(existing["outcome_at"] or self._today_string())
        elif target == "applied" and aligned_status is not None:
            # B20-B (Q1=A/Q2=A): revive already moved the job back to an
            # active stage; align the fact source with the job projection.
            assignments.append("status = ?")
            params.append(aligned_status)
        params.extend([tenant_id, job_id])
        conn.execute(
            f"UPDATE job_applications SET {', '.join(assignments)}"
            " WHERE tenant_id = ? AND job_id = ?",
            params,
        )

    def sync_job_application_status(
        self,
        tenant_id: str,
        job_id: str,
        status: str,
    ) -> Optional[dict[str, Any]]:
        """Mirror one job status move into the application fact source.

        The legacy PATCH entry uses this for every post-delivery status
        (applied / interview / offer / withdrawn / rejected) so the funnel and
        the board cannot drift apart. Returns the application row, or ``None``
        when the job does not exist or a never-delivered job is closed out.
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                job = conn.execute(
                    "SELECT * FROM library_jobs"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
                if job is None:
                    return None
                self._sync_application_for_status(
                    conn, tenant_id, job_id, job, status
                )
                row = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
        return self._application_row(row) if row is not None else None

    def upsert_job_application(
        self,
        tenant_id: str,
        job_id: str,
        *,
        channel: str = "",
        applied_at: str | None = None,
        notes: str = "",
    ) -> Optional[dict[str, Any]]:
        """Record (or refresh) the application for one job.

        ADR-0067: binds the current final-draft version + sha256 so the P0
        evidence chain can point at exactly what was submitted. Recording a
        real delivery does not require a saved draft: without one the row
        honestly carries ``version_id=NULL`` / ``final_draft_version=0`` /
        ``draft_sha256=''``.
        """
        now = time.time()
        requested_applied = (applied_at or "").strip()
        applied = requested_applied or self._today_string()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                job = conn.execute(
                    "SELECT final_draft, final_draft_version, applied_at, status"
                    " FROM library_jobs WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
                if job is None:
                    return None
                version_id, draft_version, sha = self._application_evidence(
                    conn, tenant_id, job_id, job
                )
                existing = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
                if existing is None:
                    conn.execute(
                        "INSERT INTO job_applications ("
                        " application_id, tenant_id, job_id, version_id,"
                        " final_draft_version, draft_sha256, channel, applied_at,"
                        " status, outcome_at, notes, created_at, updated_at"
                        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'applied', NULL, ?, ?, ?)",
                        (
                            uuid.uuid4().hex, tenant_id, job_id, version_id,
                            draft_version, sha, channel.strip(), applied,
                            notes, now, now,
                        ),
                    )
                else:
                    aligned_status = _aligned_application_status(
                        existing["status"], job["status"]
                    )
                    if aligned_status is not None:
                        # Issue #224 / B20-B (Q1=A/Q2=A): a revive already
                        # moved the job back to an active stage; align the
                        # fact source so the funnel does not stay stuck on
                        # the terminal application status.
                        conn.execute(
                            "UPDATE job_applications SET status = ?,"
                            " updated_at = ?"
                            " WHERE tenant_id = ? AND job_id = ?",
                            (aligned_status, now, tenant_id, job_id),
                        )
                    # B20-B (Q3=A/Q5=A): a refresh without an explicit date or
                    # channel keeps the recorded delivery facts; explicit
                    # values still override them.
                    effective_channel = (
                        channel.strip() or (existing["channel"] or "").strip()
                    )
                    effective_applied = (
                        requested_applied
                        or (existing["applied_at"] or "").strip()
                        or applied
                    )
                    conn.execute(
                        "UPDATE job_applications SET version_id = ?,"
                        " final_draft_version = ?, draft_sha256 = ?, channel = ?,"
                        " applied_at = ?, notes = ?, updated_at = ?"
                        " WHERE tenant_id = ? AND job_id = ?",
                        (
                            version_id, draft_version, sha, effective_channel,
                            effective_applied,
                            notes or (existing["notes"] or ""), now,
                            tenant_id, job_id,
                        ),
                    )
                current = (job["status"] or "").strip()
                if not (job["applied_at"] or "").strip():
                    conn.execute(
                        "UPDATE library_jobs SET applied_at = ?, updated_at = ?"
                        " WHERE tenant_id = ? AND job_id = ?",
                        (applied, now, tenant_id, job_id),
                    )
                if current in ("", "draft", "未投递"):
                    conn.execute(
                        "UPDATE library_jobs SET status = '已投递', updated_at = ?"
                        " WHERE tenant_id = ? AND job_id = ?",
                        (now, tenant_id, job_id),
                    )
                row = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
        return self._application_row(row) if row is not None else None

    def update_job_application_outcome(
        self,
        tenant_id: str,
        job_id: str,
        status: str,
        *,
        outcome_at: str | None = None,
        notes: str | None = None,
    ) -> Optional[dict[str, Any]]:
        """Record the outcome (interview / offer / rejected / withdrawn)."""
        value = str(status or "").strip()
        if value not in self._APPLICATION_STATUSES:
            raise UserStoreError("Invalid application status: " + value)
        now = time.time()
        outcome = (outcome_at or "").strip() or self._today_string()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                existing = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
                if existing is None:
                    return None
                if canonical_status(existing["status"]) == "rejected" and value != "rejected":
                    raise UserStoreError(
                        "Rejected application is terminal; revive the job first"
                    )
                conn.execute(
                    "UPDATE job_applications SET status = ?, outcome_at = ?,"
                    " notes = ?, updated_at = ?"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (
                        value, outcome,
                        existing["notes"] if notes is None else notes,
                        now, tenant_id, job_id,
                    ),
                )
                label = self._APPLICATION_STATUS_LABELS.get(value)
                if label:
                    conn.execute(
                        "UPDATE library_jobs SET status = ?, updated_at = ?"
                        " WHERE tenant_id = ? AND job_id = ?",
                        (label, now, tenant_id, job_id),
                    )
                row = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
        return self._application_row(row) if row is not None else None

    def job_timeline(
        self, tenant_id: str, job_id: str
    ) -> Optional[dict[str, Any]]:
        """One-screen timeline: job -> alignment -> versions -> application."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                job = conn.execute(
                    "SELECT job_id, title, status, created_at, generated_at,"
                    " alignment_status, alignment_reason, model"
                    " FROM library_jobs WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
                if job is None:
                    return None
                versions = conn.execute(
                    "SELECT version, version_id, sha256, created_at, source"
                    " FROM final_draft_versions"
                    " WHERE tenant_id = ? AND job_id = ? ORDER BY version",
                    (tenant_id, job_id),
                ).fetchall()
                application = conn.execute(
                    "SELECT * FROM job_applications"
                    " WHERE tenant_id = ? AND job_id = ?",
                    (tenant_id, job_id),
                ).fetchone()
        events: list[dict[str, Any]] = [{
            "at": job["created_at"],
            "kind": "created",
            "label": "岗位入库",
            "detail": job["title"] or "",
        }]
        if job["generated_at"] or job["alignment_status"] in ("succeeded", "failed"):
            status_text = "对齐完成" if job["alignment_status"] == "succeeded" else "对齐失败"
            detail = job["alignment_reason"] or job["model"] or ""
            events.append({
                "at": job["generated_at"] or job["created_at"],
                "kind": "alignment",
                "label": status_text,
                "detail": detail,
            })
        for row in versions:
            events.append({
                "at": row["created_at"],
                "kind": "final_draft",
                "label": "保存定稿 v" + str(row["version"]),
                "detail": (row["sha256"] or "")[:10],
            })
        if application is not None:
            events.append({
                "at": application["created_at"],
                "kind": "application",
                "label": "记录投递",
                "detail": " · ".join(
                    item for item in (
                        application["applied_at"] or "",
                        application["channel"] or "",
                        ("sha " + (application["draft_sha256"] or "")[:10])
                        if application["draft_sha256"] else "",
                    ) if item
                ),
            })
            if application["status"] and application["status"] != "applied":
                events.append({
                    "at": application["updated_at"],
                    "kind": "outcome",
                    "label": "投递结果：" + application["status"],
                    "detail": application["outcome_at"] or "",
                })
        events.sort(key=lambda item: item["at"] or 0)
        return {"job_id": job_id, "events": events}

    def save_alignment(
        self,
        tenant_id: str,
        job_id: str,
        jd_profile: dict[str, Any] | None = None,
        gap_report: dict[str, Any] | None = None,
        match_score: float | None = None,
        match_score_detail: dict[str, Any] | None = None,
        match_reason: str | None = None,
        match_updated_at: float | None = None,
        diffs: list[dict[str, Any]] | None = None,
        invalid_diffs: list[dict[str, Any]] | None = None,
        draft: str | None = None,
        eval_score: dict[str, Any] | None = None,
        model: str | None = None,
        prompt_version: str | None = None,
        alignment_status: str = "succeeded",
        last_alignment_error: str | None = None,
        usable_diffs: int | None = None,
        alignment_reason: str | None = None,
    ) -> Optional[dict[str, Any]]:
        """Persist a terminal alignment product for one library job.

        ``last_alignment_error`` doubles as a hint field on succeeded runs:
        a degraded tailor pass writes the reason here so the UI can show
        "诊断完成 · 改写未产出" instead of a bare zero-diff success. Pass
        None on normal runs to clear any stale hint.

        ``usable_diffs`` (#111 / ADR-0041 决定 5): count of diffs that survive
        the noop filter and #74 gate — defaults to ``len(diffs)`` because
        callers pass only kept diffs here; the caller may pass an explicit
        value when it also knows about blocked output.
        """
        if alignment_status not in (
            "idle",
            "queued",
            "running",
            "succeeded",
            "failed",
        ):
            raise UserStoreError(f"Invalid alignment_status: {alignment_status}")
        _validate_alignment_reason(alignment_reason)
        usable = len(diffs or []) if usable_diffs is None else int(usable_diffs)
        now = time.time()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT 1 FROM library_jobs "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                conn.execute(
                    "UPDATE library_jobs SET "
                    "jd_profile_json = ?, gap_report_json = ?, "
                    "match_score = ?, match_score_detail_json = ?, "
                    "match_reason = ?, match_updated_at = ?, "
                    "alignment_status = ?, last_alignment_error = ?, "
                    "alignment_reason = ?, "
                    "diffs_json = ?, invalid_diffs_json = ?, "
                    "usable_diffs = ?, draft = ?, "
                    "eval_score_json = ?, model = ?, prompt_version = ?, "
                    "generated_at = ?, updated_at = ? "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (
                        (
                            json.dumps(jd_profile, ensure_ascii=False)
                            if jd_profile is not None
                            else None
                        ),
                        (
                            json.dumps(gap_report, ensure_ascii=False)
                            if gap_report is not None
                            else None
                        ),
                        match_score,
                        (
                            json.dumps(match_score_detail, ensure_ascii=False)
                            if match_score_detail is not None
                            else None
                        ),
                        match_reason,
                        match_updated_at,
                        alignment_status,
                        last_alignment_error,
                        alignment_reason,
                        json.dumps(diffs or [], ensure_ascii=False),
                        json.dumps(invalid_diffs or [], ensure_ascii=False),
                        usable,
                        draft,
                        (
                            json.dumps(eval_score, ensure_ascii=False)
                            if eval_score is not None
                            else None
                        ),
                        model,
                        prompt_version,
                        now,
                        now,
                        job_id,
                        tenant_id,
                    ),
                )
        return self.get_job(tenant_id, job_id)

    def list_alignment_pending(
        self, tenant_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return library jobs whose alignment is queued/running (O3 recovery).

        These records are normally transient while a workbench analysis is in
        flight. Startup recovery scans them to detect the crash window where
        the registry job reached a terminal state but the alignment product
        was never persisted.
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                if tenant_id is None:
                    rows = conn.execute(
                        "SELECT * FROM library_jobs "
                        "WHERE alignment_status IN ('queued', 'running') "
                        "ORDER BY created_at ASC"
                    ).fetchall()
                else:
                    rows = conn.execute(
                        "SELECT * FROM library_jobs "
                        "WHERE tenant_id = ? "
                        "AND alignment_status IN ('queued', 'running') "
                        "ORDER BY created_at ASC",
                        (tenant_id,),
                    ).fetchall()
                return [self._row_to_library_job(row) for row in rows]

    def bulk_update_status(
        self,
        tenant_id: str,
        job_ids: Sequence[str],
        status: str,
        expected_status: str | None = None,
    ) -> list[dict[str, Any]]:
        """Update many job statuses in one SQLite transaction.

        Returns per-row ``updated`` / ``not_found`` / ``conflict`` results.
        ``expected_status`` enables an optimistic lock: rows in a different
        canonical status are reported as conflicts and left unchanged.
        """
        if not job_ids:
            return []
        status = canonical_status(_validate_status(status))
        expected = (
            canonical_status(_validate_status(expected_status))
            if expected_status is not None
            else None
        )
        results: list[dict[str, Any]] = []
        now = time.time()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                for job_id in job_ids:
                    row = conn.execute(
                        "SELECT * FROM library_jobs "
                        "WHERE job_id = ? AND tenant_id = ?",
                        (job_id, tenant_id),
                    ).fetchone()
                    if row is None:
                        results.append(
                            {
                                "job_id": job_id,
                                "updated": False,
                                "status": "not_found",
                                "job": None,
                            }
                        )
                        continue
                    if (
                        expected is not None
                        and canonical_status(row["status"]) != expected
                    ):
                        results.append(
                            {
                                "job_id": job_id,
                                "updated": False,
                                "status": "conflict",
                                "job": self._row_to_library_job(row),
                            }
                        )
                        continue
                    if (
                        canonical_status(row["status"]) == "rejected"
                        and canonical_status(status) != "rejected"
                    ):
                        # B6-RA: rejected is terminal; only the explicit revive
                        # action (PATCH revive=true) can reopen it.
                        results.append(
                            {
                                "job_id": job_id,
                                "updated": False,
                                "status": "conflict",
                                "job": self._row_to_library_job(row),
                            }
                        )
                        continue
                    if canonical_status(status) == "rejected" and not (
                        can_transition_status(row["status"], "rejected")
                    ):
                        # B6-RA: 拒信 is a delivery outcome — a never-delivered
                        # (draft) or already-closed offer/withdrawn job cannot
                        # be moved into it by a board drop.
                        results.append(
                            {
                                "job_id": job_id,
                                "updated": False,
                                "status": "conflict",
                                "job": self._row_to_library_job(row),
                            }
                        )
                        continue
                    if _is_closed_terminal_delivery_transition(
                        canonical_status(row["status"]),
                        status,
                        targets=_BULK_GUARDED_DELIVERY_STATUSES,
                    ):
                        # B20-D (Q1=A/Q2=A/Q3=A): a closed terminal job without
                        # a delivery fact must not be moved into applied /
                        # interview / offer by a board bulk action. Report a
                        # per-row conflict before any write or append-only side
                        # effect (including snapshots).
                        has_application = (
                            conn.execute(
                                "SELECT 1 FROM job_applications "
                                "WHERE tenant_id = ? AND job_id = ? LIMIT 1",
                                (tenant_id, job_id),
                            ).fetchone()
                            is not None
                        )
                        if _closed_terminal_without_delivery_fact(
                            canonical_status(row["status"]),
                            status,
                            has_application=has_application,
                            targets=_BULK_GUARDED_DELIVERY_STATUSES,
                        ):
                            results.append(
                                {
                                    "job_id": job_id,
                                    "updated": False,
                                    "status": "conflict",
                                    "job": self._row_to_library_job(row),
                                    "error": (
                                        "从未投递的岗位不能批量标记为已投递/面试中/"
                                        "已拿Offer；请使用记录投递或先重新打开为草稿"
                                    ),
                                }
                            )
                            continue
                    if (
                        canonical_status(status) == "applied"
                        and canonical_status(row["status"]) != "draft"
                    ):
                        # Append-only re-record: keep the existing status and
                        # timeline, and only freeze a new snapshot version.
                        self._insert_application_snapshot(
                            conn,
                            tenant_id,
                            job_id,
                            final_draft=row["final_draft"],
                            match_score=row["match_score"],
                            master_resume_id=row["workbench_resume_id"],
                            applied_at=(
                                row["applied_at"]
                                or time.strftime("%Y-%m-%d")
                            ),
                        )
                        # The board move is the delivery fact: keep the
                        # application spine in sync in the same transaction.
                        self._sync_application_for_status(
                            conn, tenant_id, job_id, row, status
                        )
                        results.append(
                            {
                                "job_id": job_id,
                                "updated": True,
                                "status": "updated",
                                "job": self._row_to_library_job(row),
                            }
                        )
                        continue
                    timeline = status_lifecycle_fields(
                        dict(row),
                        status,
                    )
                    if timeline:
                        columns = ["status = ?", "updated_at = ?"]
                        params: list[Any] = [status, now]
                        for field, value in timeline.items():
                            columns.append(f"{field} = ?")
                            params.append(value or None)
                    else:
                        columns = ["status = ?", "updated_at = ?"]
                        params = [status, now]
                    params.extend([job_id, tenant_id])
                    cursor = conn.execute(
                        f"UPDATE library_jobs SET {', '.join(columns)} "
                        "WHERE job_id = ? AND tenant_id = ?",
                        params,
                    )
                    if cursor.rowcount == 0:
                        results.append(
                            {
                                "job_id": job_id,
                                "updated": False,
                                "status": "conflict",
                                "job": self._row_to_library_job(row),
                            }
                        )
                        continue
                    updated_row = conn.execute(
                        "SELECT * FROM library_jobs "
                        "WHERE job_id = ? AND tenant_id = ?",
                        (job_id, tenant_id),
                    ).fetchone()
                    if canonical_status(status) == "applied":
                        self._insert_application_snapshot(
                            conn,
                            tenant_id,
                            job_id,
                            final_draft=updated_row["final_draft"],
                            match_score=updated_row["match_score"],
                            master_resume_id=updated_row[
                                "workbench_resume_id"
                            ],
                            applied_at=(
                                updated_row["applied_at"]
                                or time.strftime("%Y-%m-%d")
                            ),
                        )
                    self._sync_application_for_status(
                        conn, tenant_id, job_id, updated_row, status
                    )
                    results.append(
                        {
                            "job_id": job_id,
                            "updated": True,
                            "status": "updated",
                            "job": self._row_to_library_job(updated_row),
                        }
                    )
        return results

    def save_bulk_status_op(
        self,
        tenant_id: str,
        idempotency_key: str,
        request_payload: dict[str, Any],
        result_payload: dict[str, Any],
    ) -> None:
        """Remember a completed bulk status operation for replay."""
        if not idempotency_key:
            return
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO kanban_bulk_ops ("
                    "idempotency_key, tenant_id, request_json, result_json, "
                    "created_at"
                    ") VALUES (?, ?, ?, ?, ?)",
                    (
                        idempotency_key,
                        tenant_id,
                        json.dumps(request_payload, ensure_ascii=False),
                        json.dumps(result_payload, ensure_ascii=False),
                        time.time(),
                    ),
                )

    def get_bulk_status_op(
        self,
        tenant_id: str,
        idempotency_key: str,
    ) -> Optional[dict[str, Any]]:
        """Return a previously completed bulk status operation."""
        if not idempotency_key:
            return None
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT request_json, result_json FROM kanban_bulk_ops "
                    "WHERE tenant_id = ? AND idempotency_key = ?",
                    (tenant_id, idempotency_key),
                ).fetchone()
                if row is None:
                    return None
                return {
                    "request": json.loads(row["request_json"]),
                    "result": json.loads(row["result_json"]),
                }

    def delete_job(
        self, tenant_id: str, job_id: str
    ) -> tuple[bool, str | None]:
        """Delete a library job and its pinned analysis job.

        Returns ``(deleted, workbench_job_id)`` so callers can also clean up
        the pinned analysis job. ``workbench_job_id`` is the analysis job id
        recorded on the deleted row, or None when no run was pinned.
        """
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT workbench_job_id FROM library_jobs "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                ).fetchone()
                if row is None:
                    return False, None
                workbench_job_id = row["workbench_job_id"]
                conn.execute(
                    "DELETE FROM library_jobs "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                )
                conn.execute(
                    "DELETE FROM application_snapshots "
                    "WHERE job_id = ? AND tenant_id = ?",
                    (job_id, tenant_id),
                )
                return True, workbench_job_id

    def salary_median(
        self, tenant_id: str, job_function: str | None = None
    ) -> Optional[float]:
        """Return the median salary_min for the tenant's jobs, or None.

        When no function is given, the library's dominant job function is
        used as the default reference segment.
        """
        conditions = [
            "tenant_id = ?",
            "salary_min IS NOT NULL",
        ]
        values: list[Any] = [tenant_id]
        resolved_function = job_function
        if resolved_function is None:
            resolved_function = self._dominant_function(
                tenant_id, values
            )
        if resolved_function:
            conditions.append("job_function = ?")
            values.append(resolved_function)
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT salary_min FROM library_jobs WHERE "
                    + " AND ".join(conditions),
                    values,
                ).fetchall()
        salaries = [float(row["salary_min"]) for row in rows]
        if not salaries:
            return None
        return float(statistics.median(salaries))

    def _dominant_function(
        self, tenant_id: str, values: list[Any]
    ) -> Optional[str]:
        """Return the most common non-null job function, or None."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT job_function, COUNT(*) AS count FROM library_jobs "
                    "WHERE tenant_id = ? AND salary_min IS NOT NULL "
                    "AND job_function IS NOT NULL "
                    "GROUP BY job_function ORDER BY count DESC, "
                    "MIN(created_at) ASC LIMIT 1",
                    values,
                ).fetchone()
                return rows["job_function"] if rows else None

    @staticmethod
    def _normalize_tags(tags: list[str] | None) -> list[str]:
        if not tags:
            return []
        seen: list[str] = []
        for tag in tags:
            value = str(tag).strip()
            if value and value not in seen:
                seen.append(value)
        return seen

    @staticmethod
    def _row_to_library_job(row: sqlite3.Row) -> dict[str, Any]:
        tags = json.loads(row["tech_tags"] or "[]")
        alignment_status = row["alignment_status"] or "idle"
        try:
            match_score_detail = (
                json.loads(row["match_score_detail_json"])
                if row["match_score_detail_json"]
                else None
            )
        except (TypeError, ValueError):
            match_score_detail = None
        # #111 / ADR-0041 决定 5 + #167：usable_diffs 和显式终态原因
        # 都是持久列；旧行仍从 gap/error 派生兼容值。no_output 继续留在
        # last_alignment_error 机读前缀里，用户文案由 reason 分流。
        usable_diffs = int(row["usable_diffs"] or 0)
        gap_report = _parse_gap_report(row["gap_report_json"])
        has_gap = gap_report_has_gap(gap_report)
        last_error = row["last_alignment_error"] or ""
        alignment_reason = _derive_alignment_reason(
            alignment_status,
            row["alignment_reason"],
            usable_diffs,
            gap_report,
        )
        return {
            "job_id": row["job_id"],
            "tenant_id": row["tenant_id"],
            "title": row["title"],
            "jd_text": row["jd_text"],
            "company": row["company"],
            "location": row["location"],
            "salary_min": row["salary_min"],
            "salary_max": row["salary_max"],
            "salary_currency": row["salary_currency"],
            "source_type": row["source_type"],
            "source_url": row["source_url"],
            "job_function": row["job_function"],
            "seniority": row["seniority"],
            "tech_tags": tags,
            "status": row["status"],
            "classification_pending": row["classification_pending"],
            "final_draft": row["final_draft"],
            "final_draft_updated_at": row["final_draft_updated_at"],
            "final_draft_version": row["final_draft_version"],
            "posting_date": row["posting_date"],
            "applied_at": row["applied_at"] or None,
            "next_step": row["next_step"] or None,
            "notes": row["notes"] or None,
            "offer_at": row["offer_at"] or None,
            "rejected_at": row["rejected_at"] or None,
            "next_step_due_at": row["next_step_due_at"] or None,
            "interview_stage": row["interview_stage"] or None,
            "application_result": row["application_result"] or None,
            "deadline": row["deadline"] or None,
            "match_stale": bool(row["match_stale"]),
            "workbench_job_id": row["workbench_job_id"],
            "workbench_resume_id": row["workbench_resume_id"],
            "workbench_resume_version": row["workbench_resume_version"],
            "tailor_granularity": row["tailor_granularity"],
            "tailor_focus": row["tailor_focus"],
            "custom_prompt": row["custom_prompt"],
            "jd_profile": (
                json.loads(row["jd_profile_json"])
                if row["jd_profile_json"]
                else None
            ),
            "gap_report": (
                json.loads(row["gap_report_json"])
                if row["gap_report_json"]
                else None
            ),
            "match_score": row["match_score"],
            "match_score_detail": match_score_detail,
            "match_reason": row["match_reason"] or None,
            "match_updated_at": row["match_updated_at"],
            "alignment_status": alignment_status,
            "last_alignment_error": row["last_alignment_error"] or None,
            "alignment_error": _human_alignment_error(last_error),
            "diffs": json.loads(row["diffs_json"] or "[]"),
            "invalid_diffs": json.loads(row["invalid_diffs_json"] or "[]"),
            "rejected_diff_ids": _parse_diff_id_list(
                row["rejected_diff_ids_json"]
            ),
            "usable_diffs": usable_diffs,
            "has_gap": has_gap,
            "alignment_reason": alignment_reason,
            "draft": row["draft"],
            "eval_score": (
                json.loads(row["eval_score_json"])
                if row["eval_score_json"]
                else None
            ),
            "model": row["model"],
            "prompt_version": row["prompt_version"],
            "generated_at": row["generated_at"],
            "analysis_ready": alignment_status == "succeeded",
            "status_canonical": canonical_status(row["status"]),
            "status_label": status_label(row["status"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # -- Automation rules (Sprint 3 pipeline) --------------------------------

    def create_rule(
        self,
        tenant_id: str,
        rule_type: str,
        value: str,
        label: str | None = None,
        enabled: int | bool = 1,
    ) -> dict[str, Any]:
        """Create one enabled automation rule for a tenant."""
        rule_type = str(rule_type or "").strip()
        if rule_type not in RULE_TYPES:
            raise UserStoreError(f"Invalid rule_type: {rule_type}")
        value = (value or "").strip()
        if not value:
            raise UserStoreError("Rule value is required")
        if rule_type == "min_salary":
            _validate_min_salary_value(value)
        rule_id = uuid.uuid4().hex
        now = time.time()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO automation_rules ("
                    "rule_id, tenant_id, rule_type, value, label, enabled, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        rule_id,
                        tenant_id,
                        rule_type,
                        value,
                        label,
                        1 if enabled else 0,
                        now,
                        now,
                    ),
                )
        rule = self.get_rule(tenant_id, rule_id)
        assert rule is not None
        return rule

    def get_rule(
        self, tenant_id: str, rule_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM automation_rules "
                    "WHERE rule_id = ? AND tenant_id = ?",
                    (rule_id, tenant_id),
                ).fetchone()
                return self._row_to_rule(row) if row else None

    def list_rules(
        self,
        tenant_id: str,
        enabled_only: bool = False,
    ) -> list[dict[str, Any]]:
        """Return a tenant's automation rules in creation order."""
        sql = "SELECT * FROM automation_rules WHERE tenant_id = ?"
        values: list[Any] = [tenant_id]
        if enabled_only:
            sql += " AND enabled = 1"
        sql += " ORDER BY created_at ASC, rowid ASC"
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(sql, values).fetchall()
                return [self._row_to_rule(row) for row in rows]

    def update_rule(
        self,
        tenant_id: str,
        rule_id: str,
        value: str | None = None,
        label: str | None = None,
        enabled: int | bool | None = None,
    ) -> Optional[dict[str, Any]]:
        """Partially update a rule; None-valued fields stay unchanged."""
        sets = ["updated_at = ?"]
        values: list[Any] = [time.time()]
        current = self.get_rule(tenant_id, rule_id)
        if current is None:
            return None
        if value is not None:
            value = (value or "").strip()
            if not value:
                raise UserStoreError("Rule value cannot be empty")
            if current["rule_type"] == "min_salary":
                _validate_min_salary_value(value)
            sets.append("value = ?")
            values.append(value)
        if label is not None:
            sets.append("label = ?")
            values.append(label)
        if enabled is not None:
            sets.append("enabled = ?")
            values.append(1 if enabled else 0)
        values.extend([rule_id, tenant_id])
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    f"UPDATE automation_rules SET {', '.join(sets)} "
                    "WHERE rule_id = ? AND tenant_id = ?",
                    values,
                )
        return self.get_rule(tenant_id, rule_id)

    def delete_rule(self, tenant_id: str, rule_id: str) -> bool:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "DELETE FROM automation_rules "
                    "WHERE rule_id = ? AND tenant_id = ?",
                    (rule_id, tenant_id),
                )
                return cursor.rowcount > 0

    @staticmethod
    def _row_to_rule(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "rule_id": row["rule_id"],
            "tenant_id": row["tenant_id"],
            "rule_type": row["rule_type"],
            "value": row["value"],
            "label": row["label"],
            "enabled": bool(row["enabled"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _ensure_initialized(self) -> None:
        super()._ensure_initialized(_JOB_LIBRARY_SCHEMA)


# ---------------------------------------------------------------------------
# Automation rules (Sprint 3 pipeline)
#
# These rows live in the same database as library_jobs, so they are exposed
# as methods on JobLibraryStore (one store, one migration journal) rather
# than a separate store class that would replay a second migration series.
# ---------------------------------------------------------------------------


def _split_rule_value(value: str) -> list[str]:
    """Split a rule value into keyword/city tokens on ASCII/CN commas."""
    return [
        token.strip()
        for token in re.split(r"[,，\s]+", (value or "").strip())
        if token.strip()
    ]


def _validate_min_salary_value(value: str) -> float:
    try:
        threshold = float((value or "").strip())
    except (TypeError, ValueError) as exc:
        raise UserStoreError(
            "min_salary rule value must be a number"
        ) from exc
    if threshold <= 0:
        raise UserStoreError("min_salary rule value must be positive")
    return threshold


