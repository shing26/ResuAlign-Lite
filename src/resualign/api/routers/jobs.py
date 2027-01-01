
import difflib
import json
import logging
import re
import threading
import time
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request

from ...alignment_lifecycle import transition_alignment
from ...app.context import context
from ...jd_analysis import jd_context_summary
from ...job_library.status_lifecycle import canonical_status
from ...llm_usage import llm_tenant_context
from ...prematch import compute_match_signals, prematch_enabled  # ADR-0064
from ...strategy import build_resume_strategy  # RA-STRATEGY-1
from ..deps import get_current_user, get_local_ingest_user
from ..schemas import (
    FinalDraftRequest,
    FinalDraftRollbackRequest,
    JobApplicationCreateRequest,
    JobApplicationOutcomeRequest,
    JobCreateRequest,
    JobExportRequest,
    JobExportResponse,
    JobImportRequest,
    JobPreanalyzeResponse,
    JobUpdateRequest,
    LocalIngestRequest,
    MatchScoreResponse,
    WorkbenchAcceptRequest,
    WorkbenchRejectRequest,
    WorkbenchRewriteRequest,
    WorkbenchRewriteResponse,
    WorkbenchRunRequest,
)
from ..services.alignment_rules import (
    annotate_noop_flags,
    strip_placeholders_in_diffs,
)
from ..services.application_funnel import build_application_funnel
from ..services.jobs import (
    PreanalyzeUnavailable,
    _match_inputs,
    _match_reason_source,
    _match_stale,
    build_job_export,
)
from ..services.resume_ranking import (  # ADR-0065
    best_resume,
    index_status,
    ranking_enabled,
    recommend_jobs,
    start_rebuild,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_SUMMARY_JD_EXCERPT_CHARS = 500
_SUMMARY_PROFILE_SKILL_LIMIT = 20
_CAMPUS_SIGNAL = re.compile(
    r"校招|校园招聘|应届|实习|管培|储备干部|202[5-9]届"
)
_SUMMARY_JOB_FIELDS = (
    "job_id",
    "title",
    "company",
    "location",
    "salary_min",
    "salary_max",
    "salary_currency",
    "source_type",
    "source_url",
    "jd_url",
    "job_function",
    "seniority",
    "tech_tags",
    "status",
    "status_canonical",
    "status_label",
    "classification_pending",
    "final_draft_version",
    "posting_date",
    "applied_at",
    "next_step",
    "notes",
    "offer_at",
    "rejected_at",
    "next_step_due_at",
    "interview_stage",
    "application_result",
    "deadline",
    "match_stale",
    "match_score",
    "match_score_detail",
    "match_reason",
    "match_updated_at",
    "alignment_status",
    "alignment_error",
    "alignment_reason",
    "usable_diffs",
    "has_gap",
    "analysis_ready",
    "created_at",
    "updated_at",
)


def _infer_audience(job: dict[str, Any]) -> str:
    """Mirror the job-hall campus signal using the full JD server-side.

    The list projection deliberately omits the JD body, so the client cannot
    re-derive this hint after loading a summary. Keep the signal set and
    precedence aligned with ``inferAudience`` in ``job-hall-model.js``.
    """
    seniority = str(job.get("seniority") or "").strip()
    if seniority in {"实习", "应届"}:
        return "campus"
    tags = job.get("tech_tags")
    haystack = " ".join(
        str(part or "")
        for part in (
            job.get("title"),
            job.get("job_function"),
            seniority,
            " ".join(tags) if isinstance(tags, list) else "",
            str(job.get("jd_text") or "")[:2000],
        )
        if part
    )
    return "campus" if _CAMPUS_SIGNAL.search(haystack) else "experienced"


def _summary_profile_skills(job: dict[str, Any]) -> list[str]:
    profile = job.get("jd_profile")
    if not isinstance(profile, dict):
        return []
    seen: set[str] = set()
    skills: list[str] = []
    for key in ("must_have_skills", "hard_skills", "nice_to_have_skills"):
        values = profile.get(key)
        if not isinstance(values, list):
            continue
        for raw in values:
            value = str(raw or "").strip()
            folded = value.casefold()
            if not value or folded in seen:
                continue
            seen.add(folded)
            skills.append(value)
            if len(skills) >= _SUMMARY_PROFILE_SKILL_LIMIT:
                return skills
    return skills


def _project_job_summary(job: dict[str, Any]) -> dict[str, Any]:
    """Keep only fields the list and board cards render.

    Heavy payloads (JD body, diffs, drafts, profile/gap JSON) are dropped
    after server-side derivations (match_stale, audience) have run.
    """
    summary = {
        key: job[key] for key in _SUMMARY_JOB_FIELDS if key in job
    }
    jd_text = str(job.get("jd_text") or "")
    summary["jd_excerpt"] = jd_text[:_SUMMARY_JD_EXCERPT_CHARS]
    summary["has_jd_profile"] = bool(job.get("jd_profile"))
    summary["profile_skills"] = _summary_profile_skills(job)
    summary["audience"] = _infer_audience(job)
    return summary


def _llm_match_reason(
    job: dict[str, Any],
    detail: dict[str, Any],
    resume_text: str,
) -> str | None:
    """Generate a one-sentence recommendation, returning None on failure."""
    try:
        config = context.build_config()
        if not config.is_llm_configured:
            return None
        system = (
            "你是一名求职匹配顾问。根据给定的岗位、主简历和四维匹配分，"
            "只输出一句中文推荐理由，说明建议投递或不投递的核心原因，"
            "不输出 Markdown，不超过 80 字。"
        )
        user = (
            f"岗位：{job.get('title') or ''}\n"
            f"JD：{(job.get('jd_text') or '')[:2000]}\n"
            f"简历：{(resume_text or '')[:2000]}\n"
            f"四维分：{detail}"
        )
        with context.OpenAIClient(config, timeout=30.0) as client:
            result = client.chat_json(system, user)
        if isinstance(result, str):
            return result.strip() or None
        if isinstance(result, dict):
            reason = result.get("reason") or result.get("text") or ""
            return str(reason).strip() or None
    except Exception:
        logger.exception("LLM match reason failed for job %s", job.get("job_id"))
    return None


@router.post('/api/jobs', status_code=201)
def create_library_job(req: JobCreateRequest, request: Request, user: dict[str, Any]=Depends(get_current_user)):
    """Ingest one job from pasted text or a JD URL."""
    context._enforce_rate_limit(request, context._import_rate_limiter)
    context.enforce_daily_llm_cap(user['user_id'])
    if not (req.jd_text or '').strip() and (not (req.jd_url or '').strip()):
        raise HTTPException(status_code=422, detail='Either jd_text or jd_url is required')
    try:
        with llm_tenant_context(user['user_id']):
            return context._create_job_from_source(user, {'title': req.title, 'jd_text': req.jd_text, 'jd_url': req.jd_url, 'company': req.company, 'location': req.location, 'salary_min': req.salary_min, 'salary_max': req.salary_max, 'salary_currency': req.salary_currency, 'source_type': req.source_type, 'source_url': req.source_url, 'job_function': req.job_function, 'seniority': req.seniority, 'tech_tags': req.tech_tags, 'status': req.status, 'posting_date': req.posting_date})
    except context.UserStoreError as exc:
        if 'Duplicate job' in str(exc):
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post('/api/jobs/local-ingest')
def local_ingest(
    req: LocalIngestRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_local_ingest_user),
):
    """Ingest a job from the collector userscript without LLM classification."""
    context._enforce_rate_limit(request, context._import_rate_limiter)
    if not (req.jd_text or '').strip():
        raise HTTPException(status_code=422, detail='jd_text is required')
    try:
        return context._local_ingest_job(
            user,
            {
                'title': req.title,
                'company': req.company,
                'location': req.location,
                'salary_text': req.salary_text,
                'job_page_url': req.job_page_url,
                'jd_text': req.jd_text,
                'site': req.site,
            },
        )
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post('/api/jobs/import')
def import_library_jobs(req: JobImportRequest, request: Request, user: dict[str, Any]=Depends(get_current_user)):
    """Queue a batch import so LLM classification never blocks the API."""
    context._enforce_rate_limit(request, context._import_rate_limiter)
    context.enforce_daily_llm_cap(user['user_id'])
    rows = context._collect_import_rows(req)
    if not rows:
        return {'queued': False, 'total': 0, 'created': 0, 'skipped': 0}
    if len(rows) > context._MAX_IMPORT_ROWS:
        raise HTTPException(status_code=422, detail=f'Import exceeds maximum of {context._MAX_IMPORT_ROWS} rows')
    import_id = uuid.uuid4().hex
    context._import_batches[import_id] = {
        'user_id': user['user_id'],
        'rows': rows,
        'created': 0,
        'skipped': 0,
        'errors': [],
        'done': False,
        'preanalyze': bool(req.preanalyze),
        'analyzed': 0,
        'job_ids': [],
        'analyze_errors': [],
    }
    threading.Thread(target=context._run_import, args=(import_id,), daemon=True).start()
    return {'queued': True, 'import_id': import_id, 'total': len(rows), 'created': 0, 'skipped': 0, 'errors': []}

@router.get('/api/jobs/import/{import_id}')
def import_status(import_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Return the progress of a queued import batch."""
    batch = context._import_batches.get(import_id)
    if batch is None or batch['user_id'] != user['user_id']:
        raise HTTPException(status_code=404, detail='Import batch not found')
    return {
        'queued': not batch['done'],
        'total': len(batch['rows']),
        'created': batch['created'],
        'skipped': batch['skipped'],
        'errors': batch['errors'],
        'analyzed': batch.get('analyzed', 0),
        'analyze_errors': batch.get('analyze_errors', []),
        'similar_existing': batch.get('similar_existing', []),
    }


@router.post('/api/jobs/preanalyze-pending')
def preanalyze_pending_jobs(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Queue zero-click preanalysis for every not-yet-analyzed library job."""
    context._enforce_rate_limit(request, context._analyze_rate_limiter)
    job_ids = context._collect_pending_preanalyze_job_ids(user['user_id'])
    if not job_ids:
        return {
            'queued': False,
            'batch_id': None,
            'total': 0,
            'analyzed': 0,
            'skipped': 0,
            'errors': [],
            'canceled': False,
        }
    batch_id = uuid.uuid4().hex
    context._preanalyze_batches[batch_id] = {
        'user_id': user['user_id'],
        'job_ids': job_ids,
        'analyzed': 0,
        'skipped': 0,
        'errors': [],
        'done': False,
        'stopped': False,
        'canceled': False,
        'stop': threading.Event(),
    }
    threading.Thread(
        target=context._run_preanalyze_batch,
        args=(batch_id,),
        daemon=True,
    ).start()
    return {
        'queued': True,
        'batch_id': batch_id,
        'total': len(job_ids),
        'analyzed': 0,
        'skipped': 0,
        'errors': [],
    }


@router.get('/api/jobs/preanalyze-pending/{batch_id}')
def preanalyze_pending_status(
    batch_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Return the progress of a queued bulk preanalysis sweep."""
    batch = context._preanalyze_batches.get(batch_id)
    if batch is None or batch['user_id'] != user['user_id']:
        raise HTTPException(status_code=404, detail='Preanalyze batch not found')
    return {
        'queued': not batch['done'],
        'total': len(batch['job_ids']),
        'analyzed': batch['analyzed'],
        'skipped': batch['skipped'],
        'errors': batch['errors'],
        'stopped': batch.get('stopped', False),
        'canceled': batch.get('canceled', False),
    }


@router.post('/api/jobs/preanalyze-pending/{batch_id}/cancel')
def cancel_preanalyze_batch(
    batch_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Stop a running bulk preanalysis sweep; analyzed results are kept."""
    batch = context._preanalyze_batches.get(batch_id)
    if batch is None or batch['user_id'] != user['user_id']:
        raise HTTPException(status_code=404, detail='Preanalyze batch not found')
    if batch['done']:
        raise HTTPException(
            status_code=409, detail='Preanalyze batch already finished'
        )
    batch['stop'].set()
    return {'batch_id': batch_id, 'canceling': True}


@router.get('/api/jobs/job-table')
def job_table_status(user: dict[str, Any] = Depends(get_current_user)):
    """Return the configured job-table sync settings and last outcome."""
    return {'job_table': context._job_table_config(user)}


@router.post('/api/jobs/job-table/sync')
def sync_job_table_route(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Read the configured job table and queue its rows for import."""
    context._enforce_rate_limit(request, context._import_rate_limiter)
    context.enforce_daily_llm_cap(user['user_id'])
    try:
        return context.sync_job_table(user)
    except context._job_table_error as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _prematch_for(
    user_id: str, job: dict[str, Any], resume_cache: dict[str, str]
) -> dict[str, Any] | None:
    """ADR-0064 UI 徽章数据（P2，审阅第三轮定边界）。

    只下发 resume ∩ JD 命中（prematch 模块按类型设计保证不含 JD-only
    词）；分母为词表内识别技能数，前端措辞须注明口径。词表盲区、缺
    钉住主简历或开关关闭时缺省不下发该字段。
    """
    if not prematch_enabled():
        return None
    resume_id = job.get('workbench_resume_id')
    if not resume_id:
        return None
    if resume_id not in resume_cache:
        resume = context._resumes.get_master_resume(user_id, resume_id)
        resume_cache[resume_id] = (resume or {}).get('content') or ''
    resume_text = resume_cache[resume_id]
    jd_text = job.get('jd_text') or ''
    if not resume_text or not jd_text:
        return None
    signals = compute_match_signals(resume_text, jd_text)
    if not signals.get('jd_skill_total'):
        return None
    return {
        'matched_skills': list(signals['matched_skills']),
        'jd_skill_total': signals['jd_skill_total'],
        'overlap_ratio': signals['overlap_ratio'],
    }


def _clean_job_diff_placeholders(job: dict[str, Any]) -> dict[str, Any]:
    """Strip legacy metric placeholders and add the no-op projection flag."""
    cleaned = dict(job)
    for key in ("diffs", "invalid_diffs"):
        value = cleaned.get(key)
        if isinstance(value, list):
            cleaned[key] = annotate_noop_flags(
                strip_placeholders_in_diffs(value)
            )
    return cleaned


@router.get('/api/jobs')
def list_library_jobs(job_function: str | None=None, seniority: str | None=None, status: str | None=None, search: str | None=None, limit: int=100, offset: int=0, sort: str="updated_at_desc", view: Literal["full", "summary"]="full", advance: str | None=None, user: dict[str, Any]=Depends(get_current_user)):
    """List library jobs with optional filters.

    ``view=summary`` is the job-hall fast path: it keeps card fields and
    server-derived hints, but never serializes the JD body or alignment
    payloads. ``view=full`` stays the default for every existing caller.

    ``advance`` narrows to one 「待推进」 lane (``pending_draft`` /
    ``unanalyzed`` / ``unaligned`` / ``failed`` / ``finalized``). The filter
    runs in SQL before LIMIT/OFFSET, so a lane is pageable on its own; an
    unknown value is a 422 rather than a silently ignored parameter.
    """
    limit = max(1, min(limit, 500))
    offset = max(0, offset)
    try:
        jobs = context._jobs.list_jobs(
            user['user_id'],
            job_function=job_function,
            seniority=seniority,
            status=status,
            search=search,
            limit=limit,
            offset=offset,
            sort=sort,
            advance=advance,
        )
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    resume_cache: dict[str, str] = {}
    for position, job in enumerate(jobs):
        summary = view == "summary"
        if not summary:
            job = _clean_job_diff_placeholders(job)
        # Must run before projection: staleness hashes the full JD body.
        job["match_stale"] = _match_stale(user['user_id'], job)
        if summary:
            job = _project_job_summary(job)
        else:
            prematch = _prematch_for(user['user_id'], job, resume_cache)
            if prematch:
                job["prematch"] = prematch
        jobs[position] = job
    return jobs

@router.get('/api/jobs/recommended')
def recommended_jobs(
    resume_id: str | None = None,
    resume_text: str | None = None,
    limit: int = 10,
    status: str | None = None,
    job_function: str | None = None,
    seniority: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Rank library jobs for one resume (ADR-0065; flag default off)."""
    if resume_id and context._resumes.get_master_resume(
        user['user_id'], resume_id
    ) is None:
        raise HTTPException(status_code=404, detail="Resume not found")
    result = recommend_jobs(
        user['user_id'],
        context._jobs,
        context._resumes,
        resume_id=resume_id,
        resume_text=resume_text,
        limit=limit,
        status=status,
        job_function=job_function,
        seniority=seniority,
    )
    result["resume_id"] = resume_id
    return result


@router.get('/api/jobs/embeddings/status')
def ranking_index_status(user: dict[str, Any] = Depends(get_current_user)):
    """Index coverage/model drift for the ranking feature (read-only)."""
    return index_status(user['user_id'])


@router.post('/api/jobs/embeddings/rebuild', status_code=202)
def rebuild_ranking_index(user: dict[str, Any] = Depends(get_current_user)):
    """Start a background index build; one in-flight build per tenant."""
    if not ranking_enabled():
        return {"started": False, "enabled": False, "reason": "disabled"}
    return start_rebuild(user['user_id'], context._jobs)


@router.get('/api/jobs/{job_id}')
def get_library_job(job_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Return one library job, falling back to an analysis job snapshot."""
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is not None:
        capture_store = getattr(context, '_capture_store', None)
        if capture_store is not None:
            snapshot = capture_store.find_by_job(user['user_id'], job_id)
            if snapshot is not None:
                job['capture'] = {
                    'capture_id': snapshot['capture_id'],
                    'url': snapshot.get('url') or '',
                    'page_title': snapshot.get('page_title') or '',
                    'source': snapshot.get('source') or 'capture',
                    'status': snapshot.get('status') or '',
                    'raw_text': snapshot.get('raw_text') or '',
                    'confirmed': snapshot.get('confirmed'),
                    'created_at': snapshot.get('created_at'),
                }
        job = _clean_job_diff_placeholders(job)
        job["match_stale"] = _match_stale(user['user_id'], job)
        prematch = _prematch_for(user['user_id'], job, {})
        if prematch:
            job["prematch"] = prematch
        return job
    return context.job_status(job_id, user)


@router.get('/api/jobs/{job_id}/best-resume')
def best_resume_for_job(
    job_id: str,
    limit: int = 3,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Suggest base resumes for one job; never writes workbench_resume_id."""
    try:
        return best_resume(
            user['user_id'],
            context._jobs,
            context._resumes,
            job_id,
            limit=limit,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Job not found") from exc


@router.post('/api/jobs/{job_id}/resume-strategy')
def job_resume_strategy(
    job_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Read-only strategy suggestion for one job (RA-STRATEGY-1).

    Returns the strategy object (complexity, direction composition, recommended
    master + project count, coverage, intent/skill-order suggestions, risks).
    Suggestion only: never writes ``workbench_resume_id``, never triggers
    alignment, never changes job status. LLM failure/timeout/no-node degrades
    to a conservative result (``degraded=true``) instead of blocking.
    """
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    jd_text = (job.get('jd_text') or '').strip()
    if not jd_text:
        raise HTTPException(
            status_code=422,
            detail={
                'message': '该岗位没有 JD 正文，无法生成策略建议。',
                'code': 'no_jd_text',
            },
        )
    resumes = context._resumes.list_master_resumes(user['user_id'])
    if not resumes:
        raise HTTPException(
            status_code=422,
            detail={
                'message': '当前账号还没有主简历，请先在「简历中心」创建后再查看策略。',
                'code': 'no_master_resume',
            },
        )
    profile_dict = job.get('jd_profile')
    if isinstance(profile_dict, str):
        try:
            profile_dict = json.loads(profile_dict)
        except (TypeError, ValueError):
            profile_dict = None
    classification = {
        'job_function': job.get('job_function'),
        'seniority': job.get('seniority'),
        'tech_tags': job.get('tech_tags') or [],
    }
    extra_vocabulary = [
        str(item.get('name') or '').strip()
        for item in context._resumes.list_resume_directions(user['user_id'])
        if str(item.get('name') or '').strip()
    ]
    quota = {'reserved': False, 'calls_before': 0}

    def _reserve_strategy_quota() -> None:
        # Called by build_resume_strategy only after its cache lookup misses,
        # right before the LLM attempt: a cache hit never reserves a slot.
        context.enforce_daily_llm_cap(user['user_id'])
        quota['reserved'] = True
        quota['calls_before'] = context._llm_usage.get_usage(
            user['user_id']
        )['calls']

    def _release_strategy_quota_if_unused() -> None:
        # Sync route: a reserved slot must be returned whenever no real LLM
        # call was recorded (no usable node, inner cache hit, or failure
        # before any provider attempt).
        if not quota['reserved']:
            return
        quota['reserved'] = False
        try:
            usage = context._llm_usage.get_usage(user['user_id'])
            if usage['calls'] == quota['calls_before'] and usage['reserves'] > 0:
                context._llm_usage.release_call(user['user_id'])
        except Exception:  # noqa: BLE001 - accounting must not mask a result
            logger.exception(
                'Failed to release strategy daily LLM slot for %s',
                user['user_id'],
            )

    try:
        return build_resume_strategy(
            user['user_id'],
            jd_text,
            profile_dict=profile_dict,
            classification=classification,
            resumes=resumes,
            node_store=context._llm_nodes,
            cache=context._cache,
            reserve_quota=_reserve_strategy_quota,
            extra_vocabulary=extra_vocabulary,
        )
    finally:
        _release_strategy_quota_if_unused()


@router.get('/api/jobs/{job_id}/snapshots')
def list_application_snapshots(
    job_id: str, user: dict[str, Any] = Depends(get_current_user)
):
    """Return a job's immutable applied-draft snapshots, newest first."""
    return context._jobs.list_application_snapshots(
        user['user_id'], job_id
    )


@router.get('/api/jobs/{job_id}/analysis-status')
def get_analysis_status(
    job_id: str, user: dict[str, Any]=Depends(get_current_user)
):
    """Return an analysis job snapshot, treating a missing job as expired."""
    snapshot = context._registry.snapshot(
        job_id, tenant_id=user['user_id']
    )
    if snapshot is None:
        return {'job_id': job_id, 'status': 'expired'}
    return snapshot

@router.post('/api/jobs/{job_id}/cancel')
def cancel_analysis_job(job_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Cancel a queued analysis job; running jobs cannot be interrupted."""
    job = context._registry.get(job_id, tenant_id=user['user_id'])
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    if not context._registry.cancel(job_id):
        raise HTTPException(status_code=409, detail='Only queued jobs can be canceled')
    stored = context._registry.get_payload(job_id)
    if stored and stored[2]:
        context._applications.set_application_job(user['user_id'], stored[2], job_id, 'draft')
    if stored and (stored[0] or {}).get('library_job_id'):
        # 取消后把徽标从 queued 拉回 idle，避免看板出现永远排队的岗位。
        try:
            transition_alignment(
                context._jobs,
                user['user_id'],
                stored[0]['library_job_id'],
                'idle',
            )
        except Exception:
            logging.getLogger(__name__).exception(
                'Failed to reset alignment_status to idle for library job %s '
                'after canceling analysis job %s',
                stored[0].get('library_job_id'),
                job_id,
            )
    return {'job_id': job_id, 'status': 'canceled'}

@router.post('/api/jobs/{job_id}/reclassify')
def reclassify_library_job(job_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Rerun LLM classification and clear the pending flag on success."""
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    jd_text = (job.get('jd_text') or '').strip()
    if not jd_text:
        raise HTTPException(status_code=422, detail='Job description text is required')
    job_functions, seniorities = context._settings_vocabulary(user['user_id'])
    context.enforce_daily_llm_cap(user['user_id'])
    with llm_tenant_context(user['user_id']):
        try:
            classification = context._classify_job(
                jd_text, job_functions, seniorities, tenant=user['user_id']
            )
        except context.LLMResponseError as exc:
            logger.warning('Reclassification failed for job %s: %s', job_id, exc)
            raise HTTPException(status_code=502, detail='自动分类暂时不可用，岗位已保留为分类待定，可稍后重试') from exc
    try:
        updated = context._jobs.update_job(user['user_id'], job_id, job_function=classification.get('job_function'), seniority=classification.get('seniority'), tech_tags=classification.get('tech_tags') or [], classification_pending=0, allowed_job_functions=job_functions, allowed_seniorities=seniorities)
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if updated is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return updated

@router.post('/api/jobs/{job_id}/final-draft')
def save_final_draft(job_id: str, req: FinalDraftRequest, user: dict[str, Any]=Depends(get_current_user)):
    """Persist a job-specific final draft and return its new version."""
    try:
        saved = context._jobs.save_final_draft(
            user['user_id'],
            job_id,
            req.draft,
            accepted_diff_ids=req.accepted_diff_ids,
        )
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if saved is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return saved


@router.get('/api/jobs/{job_id}/final-draft/versions')
def list_final_draft_versions(job_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """ADR-0066: final-draft history, oldest first (metadata only)."""
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return {
        'job_id': job_id,
        'current_version': int(job.get('final_draft_version') or 0),
        'versions': context._jobs.list_final_draft_versions(user['user_id'], job_id),
    }


@router.get('/api/jobs/{job_id}/final-draft/versions/{version}')
def get_final_draft_version(
    job_id: str, version: int, user: dict[str, Any]=Depends(get_current_user)
):
    row = context._jobs.get_final_draft_version(user['user_id'], job_id, version)
    if row is None:
        raise HTTPException(status_code=404, detail='Version not found')
    return row


@router.get('/api/jobs/{job_id}/final-draft/versions/{version}/diff')
def diff_final_draft_versions(
    job_id: str,
    version: int,
    against: int,
    user: dict[str, Any]=Depends(get_current_user),
):
    """Unified diff between two persisted versions (against -> version)."""
    left = context._jobs.get_final_draft_version(user['user_id'], job_id, against)
    right = context._jobs.get_final_draft_version(user['user_id'], job_id, version)
    if left is None or right is None:
        raise HTTPException(status_code=404, detail='Version not found')
    lines = list(difflib.unified_diff(
        (left.get('draft') or '').splitlines(),
        (right.get('draft') or '').splitlines(),
        fromfile='v' + str(against),
        tofile='v' + str(version),
        lineterm='',
    ))
    added = sum(1 for line in lines if line.startswith('+') and not line.startswith('+++'))
    removed = sum(1 for line in lines if line.startswith('-') and not line.startswith('---'))
    return {
        'job_id': job_id,
        'from_version': against,
        'to_version': version,
        'added': added,
        'removed': removed,
        'diff': lines,
    }


@router.post('/api/jobs/{job_id}/final-draft/rollback')
def rollback_final_draft(
    job_id: str,
    req: FinalDraftRollbackRequest,
    user: dict[str, Any]=Depends(get_current_user),
):
    """Restore an old version by appending it as a new version (no deletes)."""
    try:
        saved = context._jobs.rollback_final_draft(user['user_id'], job_id, req.version)
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if saved is None:
        raise HTTPException(status_code=404, detail='Version not found')
    return saved


@router.get('/api/analytics/application-funnel')
def application_funnel(user: dict[str, Any]=Depends(get_current_user)):
    """ADR-0067/C: adoption -> interview funnel (small-sample self-use view)."""
    return build_application_funnel(user['user_id'], context._jobs)


@router.post('/api/jobs/{job_id}/application')
def record_job_application(
    job_id: str,
    req: JobApplicationCreateRequest,
    user: dict[str, Any]=Depends(get_current_user),
):
    """ADR-0067: record an application bound to the current final draft."""
    try:
        row = context._jobs.upsert_job_application(
            user['user_id'],
            job_id,
            channel=req.channel,
            applied_at=req.applied_at,
            notes=req.notes,
        )
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return row


@router.get('/api/jobs/{job_id}/application')
def get_job_application(
    job_id: str, user: dict[str, Any]=Depends(get_current_user)
):
    row = context._jobs.get_job_application(user['user_id'], job_id)
    if row is None:
        raise HTTPException(status_code=404, detail='Application not found')
    return row


@router.patch('/api/jobs/{job_id}/application')
def update_job_application(
    job_id: str,
    req: JobApplicationOutcomeRequest,
    user: dict[str, Any]=Depends(get_current_user),
):
    """ADR-0067: record the outcome after applying."""
    try:
        row = context._jobs.update_job_application_outcome(
            user['user_id'],
            job_id,
            req.status,
            outcome_at=req.outcome_at,
            notes=req.notes,
        )
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail='Application not found')
    return row


@router.get('/api/jobs/{job_id}/timeline')
def get_job_timeline(
    job_id: str, user: dict[str, Any]=Depends(get_current_user)
):
    """ADR-0067: one-screen timeline from job to application outcome."""
    data = context._jobs.job_timeline(user['user_id'], job_id)
    if data is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return data


@router.post(
    '/api/jobs/{job_id}/exports',
    response_model=JobExportResponse,
)
def export_final_draft(
    job_id: str,
    req: JobExportRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> JobExportResponse:
    """Export a persisted final draft as Markdown, JSON, or print HTML."""
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    if not (job.get('final_draft') or '').strip():
        raise HTTPException(
            status_code=422,
            detail='尚未保存定稿，请先在工作台保存定稿后再导出',
        )
    payload = build_job_export(job, req.format)
    # ADR-0066：导出携带版本身份（JSON/Markdown 的 meta），PDF 打印件不显示。
    version_row = context._jobs.current_final_draft_version(user['user_id'], job_id)
    if version_row:
        payload.setdefault('meta', {})
        payload['meta']['final_draft_sha256'] = version_row.get('sha256')
        payload['meta']['final_draft_version_id'] = version_row.get('version_id')
    return JobExportResponse(**payload)

@router.patch('/api/jobs/{job_id}')
async def update_library_job(job_id: str, req: JobUpdateRequest, request: Request, user: dict[str, Any]=Depends(get_current_user)):
    """Update editable job fields such as tags, salary, and status."""
    job_functions, seniorities = context._settings_vocabulary(user['user_id'])
    raw_timeline = await context._read_timeline_extras(request)
    # Explicit null and empty string both clear a timeline field (U10);
    # the store turns "" into a NULL write while None stays "unchanged".
    timeline = {
        key: ("" if value is None else value)
        for key, value in raw_timeline.items()
    }
    try:
        job = context._jobs.update_job(user['user_id'], job_id, title=req.title, jd_text=req.jd_text, company=req.company, location=req.location, salary_min=req.salary_min, salary_max=req.salary_max, salary_currency=req.salary_currency, source_type=req.source_type, source_url=req.source_url, job_function=req.job_function, seniority=req.seniority, tech_tags=req.tech_tags, status=req.status, posting_date=req.posting_date, applied_at=timeline.get('applied_at'), next_step=timeline.get('next_step'), notes=timeline.get('notes'), offer_at=timeline.get('offer_at'), rejected_at=timeline.get('rejected_at'), next_step_due_at=timeline.get('next_step_due_at'), interview_stage=timeline.get('interview_stage'), application_result=req.application_result, deadline=req.deadline, tailor_granularity=req.tailor_granularity, tailor_focus=req.tailor_focus, custom_prompt=req.custom_prompt, allowed_job_functions=job_functions, allowed_seniorities=seniorities, revive=req.revive)
    except context.UserStoreError as exc:
        if 'Duplicate job' in str(exc):
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    # ADR-0067：旧「记录投递」按钮与看板终态拖拽仍走 PATCH 写 status/applied_at，
    # 这里把每个投递后状态都同步到事实源（绑定当前定稿版本；没有定稿时如实记
    # unbound 证据）。事实源写失败必须让请求失败，不能向用户显示成功而漏斗里
    # 没有这条记录。
    applied_at = timeline.get('applied_at')
    target_status = canonical_status(req.status) if req.status else ''
    post_delivery = ('applied', 'interview', 'offer', 'withdrawn', 'rejected')
    if target_status in post_delivery:
        sync_status = target_status
    elif applied_at and not target_status:
        # Only an applied-date edit without an explicit status means 已投递;
        # an explicit draft/其他 status must never create an application.
        sync_status = 'applied'
    else:
        sync_status = ''
    if sync_status:
        try:
            if sync_status == 'applied':
                # 保留旧的「记录投递」路径：一次写入同时刷新证据与 applied_at。
                application = context._jobs.upsert_job_application(
                    user['user_id'], job_id, applied_at=applied_at or None
                )
            else:
                application = context._jobs.sync_job_application_status(
                    user['user_id'], job_id, sync_status
                )
        except context.UserStoreError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        # withdrawn/rejected 对从未投递的岗位是合法的 no-op；其余状态必须拿到
        # 事实源行（B6-RA：拒信与放弃一样只更新已存在的 application）。
        if application is None and sync_status not in ('withdrawn', 'rejected'):
            raise HTTPException(status_code=404, detail='Job not found')
    return job

@router.delete('/api/jobs/{job_id}', status_code=204)
def delete_library_job(job_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Delete a library job and any pinned analysis job."""
    deleted, workbench_job_id = context._jobs.delete_job(
        user['user_id'], job_id
    )
    if not deleted:
        raise HTTPException(status_code=404, detail='Job not found')
    if workbench_job_id:
        context._registry.delete(workbench_job_id, tenant_id=user['user_id'])
    return None

@router.post('/api/jobs/{job_id}/workbench', status_code=202)
def run_workbench(job_id: str, req: WorkbenchRunRequest, request: Request, user: dict[str, Any]=Depends(get_current_user)):
    """Queue a per-job pipeline run pinned to a Master Resume version."""
    context._enforce_rate_limit(request, context._analyze_rate_limiter)
    # P1-1：_queue_job 内部会原子预留每日 cap 名额，这里只做非预留预检。
    context.check_daily_llm_cap(user['user_id'])
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    # B12-RA：停等（前端只重置本地面板）后立刻重跑会让同一岗位串行跑两轮
    # 完整流水线。这里在预留每日名额（_queue_job）与 LLM 预检之前短路：只要
    # 当前钉住的注册任务仍在排队/运行，就显式 409 让用户等待，而不是悄悄
    # 再付一轮费用。
    pinned_job_id = job.get('workbench_job_id')
    if pinned_job_id:
        pinned = context._registry.get(
            pinned_job_id, tenant_id=user['user_id']
        )
        if pinned is not None and pinned.status in ('queued', 'running'):
            raise HTTPException(
                status_code=409,
                detail='该岗位已有对齐任务在运行，请等待完成后再重跑',
            )
    resume = context._resumes.get_master_resume(user['user_id'], req.master_resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    config = context.build_config()
    if not config.is_llm_configured:
        raise HTTPException(status_code=503, detail='LLM 未配置。请设置 API Key（远程供应商）或激活 Ollama 本地节点。')
    # Phase A1/E: pre-flight probe of the serving node. Definitive
    # auth/quota failures (401/402/403) and local-node connectivity
    # failures block with an actionable message instead of a 90s timeout
    # then a failed job. Remote network/timeout states stay non-blocking
    # so a cloud flake never blocks queueing; failures still surface via
    # last_alignment_error (A3).
    probe_ok, probe_message = context._probe_active_llm_quick(
        user['user_id']
    )
    if not probe_ok:
        raise HTTPException(
            status_code=422, detail=probe_message or '模型服务鉴权失败，请检查设置'
        )
    cached_diagnosis = context._cached_diagnosis(resume, config, user['user_id'])
    # F1: per-run Eval switch. Explicit True/False from the request wins;
    # None (not specified) falls back to the settings-page global default.
    run_eval = req.run_eval
    if run_eval is None:
        run_eval = context._settings_store.get_settings(
            user['user_id']
        ).get('eval_default', False)
    payload = {'resume_text': resume['content'], 'jd_text': job['jd_text'], 'jd_url': job.get('source_url'), 'run_eval': run_eval, 'granularity': req.granularity, 'prompt_focus': req.prompt_focus, 'custom_prompt': req.custom_prompt, 'master_resume_id': req.master_resume_id, 'library_job_id': job_id}
    if cached_diagnosis is not None:
        payload['precomputed_diagnosis'] = cached_diagnosis
    analysis_job_id = context._queue_job(user, payload, workbench=True)
    # 重跑时把 alignment_status 拉回 queued：否则上一轮的 succeeded 会残留，
    # 轮询方（前端/冒烟）会误判新任务已完成而读到旧的 diffs（2026-08-27 CI 复现）。
    transition_alignment(
        context._jobs,
        user['user_id'],
        job_id,
        'queued',
        workbench_job_id=analysis_job_id,
        workbench_resume_id=req.master_resume_id,
        workbench_resume_version=resume['current_version'],
        tailor_granularity=req.granularity,
        tailor_focus=req.prompt_focus,
        custom_prompt=req.custom_prompt,
    )
    return {'job_id': analysis_job_id, 'status': 'queued', 'workbench': True}

@router.post('/api/jobs/{job_id}/workbench/accept')
def accept_workbench_diffs(job_id: str, req: WorkbenchAcceptRequest, user: dict[str, Any]=Depends(get_current_user)):
    """Apply accepted diff indices to the pinned resume and return a draft."""
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    # 2026-10-26（P2 自用线卡点）：此前只从内存 job registry 取建议，历史
    # 运行过期后「建议看得见、却无法采纳」（19 个可用建议岗位全部命中）。
    # 回退顺序：registry 结果 → 持久化的 diffs_json。
    diffs: list[dict[str, Any]] | None = None
    analysis_job = context._registry.get(
        job.get('workbench_job_id') or '', tenant_id=user['user_id']
    )
    if analysis_job is not None and analysis_job.status == 'succeeded':
        diffs = (analysis_job.result or {}).get('diffs') or []
    if diffs is None:
        diffs = job.get('diffs') or []
        if not diffs:
            raise HTTPException(
                status_code=404, detail='Workbench job not found or not finished'
            )
    pinned_version = job.get('workbench_resume_version')
    resume_id = job.get('workbench_resume_id') or ''
    if pinned_version is None:
        pinned = context._resumes.get_master_resume(
            user['user_id'], resume_id
        )
        if pinned is not None:
            # Legacy rows predate version pinning: pin the version actually
            # used so a later source save cannot shift this job's base text.
            pinned_version = pinned.get('current_version')
            if pinned_version is not None:
                context._jobs.update_job(
                    user['user_id'],
                    job_id,
                    workbench_resume_version=int(pinned_version),
                )
    else:
        pinned = context._resumes.get_master_resume_version(
            user['user_id'], resume_id, int(pinned_version)
        )
    if pinned is None:
        raise HTTPException(status_code=404, detail='Pinned master resume not found')
    base_text = pinned['content']
    draft, applied_count = context._apply_diffs(base_text, diffs, req.accepted_indices)
    return {'draft': draft, 'accepted_count': applied_count, 'total_diffs': len(diffs)}


@router.post('/api/jobs/{job_id}/workbench/reject')
def reject_workbench_diffs(
    job_id: str,
    req: WorkbenchRejectRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Persist skipped workbench suggestions for one library job.

    Tenant-scoped and idempotent: only ids present in the job's current diffs
    are stored, unknown ids are ignored, and previously skipped ids stay
    skipped. A diff already accepted into the latest final draft is never
    marked skipped — it answers 409 so the two states stay mutually exclusive.
    """
    result = context._jobs.reject_job_diffs(
        user['user_id'], job_id, req.diff_ids
    )
    if result is None:
        raise HTTPException(status_code=404, detail='Job not found')
    if result['accepted_conflict_ids']:
        raise HTTPException(
            status_code=409,
            detail='该条建议已采纳，不能同时标记为跳过',
        )
    # Keep an already-open workstation session's job snapshot in sync so
    # re-pulling that session also restores the skip state (AC6).
    session = context._session_store.find_by_job(job_id, user['user_id'])
    if session is not None:
        updated = context._jobs.get_job(user['user_id'], job_id)
        if updated is not None:
            context._session_store.update(
                session['session_id'], {'job': updated}
            )
    return {'rejected_diff_ids': result['rejected_diff_ids']}


@router.post(
    '/api/jobs/{job_id}/preanalyze',
    response_model=JobPreanalyzeResponse,
)
def preanalyze_library_job(
    job_id: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Run classifier + JD profile/gap without tailoring; idempotent."""
    context._enforce_rate_limit(request, context._analyze_rate_limiter)
    try:
        result = context.preanalyze_job(user, job_id)
    except PreanalyzeUnavailable as exc:
        raise HTTPException(
            status_code=exc.status_code, detail=exc.detail
        ) from exc
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if result is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return JobPreanalyzeResponse(**result)


@router.post(
    '/api/jobs/{job_id}/match',
    response_model=MatchScoreResponse,
)
def recompute_job_match(
    job_id: str,
    user: dict[str, Any] = Depends(get_current_user),
) -> MatchScoreResponse:
    """Recompute the four-dimension match score with a one-sentence reason."""
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    resume_text, resume_id = _match_inputs(user['user_id'], job)
    if (
        not resume_id
        or not job.get("jd_profile")
        or not job.get("gap_report")
    ):
        return MatchScoreResponse(
            job_id=job_id,
            status="blocked",
            recomputed=False,
            match_reason="请先选择主简历并完成 JD 画像与差距分析",
            match_stale=True,
        )
    detail = context.compute_match_score(
        job.get("jd_text"),
        job.get("jd_profile"),
        job.get("gap_report"),
        job.get("eval_score"),
        resume_text,
        resume_id,
    )
    if job.get("match_updated_at") and context.snapshot_matches(
        job.get("match_score_detail"),
        job.get("jd_text"),
        resume_text,
        resume_id,
    ):
        return MatchScoreResponse(
            job_id=job_id,
            status="ready"
            if _match_reason_source(job) == "llm"
            else "fallback",
            recomputed=False,
            match_score=job.get("match_score"),
            match_score_detail=job.get("match_score_detail"),
            match_reason=job.get("match_reason"),
            match_reason_source=_match_reason_source(job),
            match_updated_at=job.get("match_updated_at"),
            match_stale=False,
        )
    context.enforce_daily_llm_cap(user['user_id'])
    with llm_tenant_context(user['user_id']):
        reason = _llm_match_reason(job, detail, resume_text)
    source = "llm" if reason else "fallback"
    if reason is None:
        reason = context.fallback_match_reason(
            detail,
            (job.get("gap_report") or {}).get("missing_keywords") or [],
        )
    now = time.time()
    updated = context._jobs.update_job(
        user['user_id'],
        job_id,
        match_score=detail["total"],
        match_score_detail=detail,
        match_reason=reason,
        match_updated_at=now,
    )
    if updated is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return MatchScoreResponse(
        job_id=job_id,
        status="ready" if source == "llm" else "fallback",
        recomputed=True,
        match_score=updated.get("match_score"),
        match_score_detail=updated.get("match_score_detail"),
        match_reason=updated.get("match_reason"),
        match_reason_source=source,
        match_updated_at=updated.get("match_updated_at"),
        match_stale=False,
    )


@router.post(
    '/api/jobs/{job_id}/workbench/rewrite',
    response_model=WorkbenchRewriteResponse,
)
def rewrite_workbench_bullet(
    job_id: str,
    req: WorkbenchRewriteRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Rewrite one persisted bullet by stable diff_id."""
    context._enforce_rate_limit(request, context._analyze_rate_limiter)
    job = context._jobs.get_job(user['user_id'], job_id)
    if job is None:
        raise HTTPException(status_code=404, detail='Job not found')
    diffs = list(job.get('diffs') or []) + list(job.get('invalid_diffs') or [])
    target = next(
        (diff for diff in diffs if diff.get('diff_id') == req.diff_id),
        None,
    )
    if target is None:
        raise HTTPException(status_code=404, detail='Diff not found')
    original = (target.get('original') or '').strip()
    if not original:
        raise HTTPException(status_code=422, detail='Original bullet is empty')
    config = context.build_config()
    if not config.is_llm_configured:
        raise HTTPException(
            status_code=503,
            detail='LLM 未配置。请设置 API Key（远程供应商）或激活 Ollama 本地节点。',
        )
    context.enforce_daily_llm_cap(user['user_id'])
    # ADR-0064：词面信号进单条重写 prompt（简历有据词；缺 resume/jd 时静默降级）
    prematch_signals = None
    if prematch_enabled():
        # 修正（审阅第三轮）：job 记录不携带 resume_text，钉住的主简历
        # 须经 _match_inputs 解析（与 match 评分路径同源）。
        _resume_text, _ = _match_inputs(user['user_id'], job)
        _jd_text = job.get('jd_text') or ''
        if _resume_text and _jd_text:
            prematch_signals = compute_match_signals(_resume_text, _jd_text)
    jd_context = jd_context_summary(
        job.get('jd_profile'),
        job.get('gap_report'),
        prematch=prematch_signals,
    )
    with llm_tenant_context(user['user_id']):
        with context.OpenAIClient(
            config,
            timeout=45.0,
            # R4 P0-2：bullet 改写非 role 直连调用，输出钳制 256（03-AIE §③）。
            max_tokens=256,
        ) as client:
            rewritten = context.rewrite_bullet(
                client,
                original,
                req.instruction,
                jd_context=jd_context,
                cache=context._cache,
                tenant=user['user_id'],
            )

    # P0（2026-09-06 安全审查 #76）：重写产物只有通过内容级校验
    # （rewrite_bullet 内部，provenance_state=verified）才能进入 diffs；
    # 编造内容留在 invalid_diffs 并携带「已拦截」原因，不再自动洗白。
    verified_rewrite = rewritten.provenance_state == 'verified'
    replacement = {
        'diff_id': target.get('diff_id'),
        'section': target.get('section', ''),
        'type': target.get('type', 'modify'),
        'original': original,
        'proposed': rewritten.proposed,
        'reason': rewritten.reason,
        'confidence': rewritten.confidence,
        'provenance': original,
        'provenance_quote': original,
        'source_span': (
            list(rewritten.source_span)
            if rewritten.source_span is not None
            else None
        ),
        'provenance_state': rewritten.provenance_state,
    }
    new_diffs = []
    replaced = False
    for diff in job.get('diffs') or []:
        if diff.get('diff_id') == req.diff_id:
            if verified_rewrite:
                new_diffs.append(replacement)
                replaced = True
            # 未通过校验：从 diffs 中移除旧条目（不留在已验证队列）。
        else:
            new_diffs.append(diff)
    if verified_rewrite and not replaced:
        new_diffs.append(replacement)
    new_invalid_diffs = [
        diff
        for diff in (job.get('invalid_diffs') or [])
        if diff.get('diff_id') != req.diff_id
    ]
    if not verified_rewrite:
        new_invalid_diffs.append(replacement)
    context._jobs.update_job(
        user['user_id'],
        job_id,
        diffs=new_diffs,
        invalid_diffs=new_invalid_diffs,
    )
    return WorkbenchRewriteResponse(
        diff_id=replacement['diff_id'],
        original=original,
        proposed=rewritten.proposed,
        reason=rewritten.reason,
        provenance_state=rewritten.provenance_state,
    )

def job_status(job_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Return the current state of a queued/running/completed job.

    Not registered as a route: GET /api/jobs/{job_id} is served by
    get_library_job, which falls back here for analysis job snapshots.
    """
    snapshot = context._registry.snapshot(job_id, tenant_id=user['user_id'])
    if snapshot is None:
        raise HTTPException(status_code=404, detail='Job not found')
    return snapshot

