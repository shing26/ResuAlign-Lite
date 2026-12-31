
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from ...app.context import context
from ...store_base import resolve_upload_dir
from ...strategy import DIRECTION_TEMPLATES, DIRECTION_VOCABULARY
from ...workspace import ResumeLibraryError
from ..deps import get_current_user
from ..schemas import (
    MasterResumeCreateRequest,
    MasterResumeRollbackRequest,
    MasterResumeUpdateRequest,
    ResumeDirectionCreateRequest,
    ResumeDirectionMatchRequest,
    ResumeDirectionOrderRequest,
    ResumeDirectionUpdateRequest,
    ResumeProfileEditRequest,
    ResumeVariantCreateRequest,
    ResumeVariantRebindRequest,
    ResumeVariantUpdateRequest,
)

router = APIRouter()


def _library_error(exc: ResumeLibraryError):
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "reason": exc.reason},
    )


def _resume_or_404(resume_id: str, user: dict[str, Any]) -> dict[str, Any]:
    resume = context._resumes.get_master_resume(
        user["user_id"], resume_id
    )
    if resume is None:
        raise HTTPException(status_code=404, detail="Master resume not found")
    return resume


def _assert_not_variant(resume: dict[str, Any]) -> None:
    if resume.get("kind") == "variant":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "variant_content_read_only",
                "reason": "方向版本正文由来源主简历同步生成，不可直接编辑",
            },
        )

@router.post('/api/master-resumes', status_code=201)
def create_master_resume(req: MasterResumeCreateRequest, user: dict[str, Any]=Depends(get_current_user)):
    """Create a master resume with its first version."""
    try:
        return context._resumes.create_master_resume(user['user_id'], req.title, req.content)
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

@router.post('/api/master-resumes/parse')
async def parse_resume_upload(file: UploadFile=File(...), user: dict[str, Any]=Depends(get_current_user)):
    """Parse an uploaded resume file and return prefilled title/content."""
    filename = (file.filename or '').strip()
    suffix = Path(filename).suffix.lower()
    if suffix not in context.SUPPORTED_EXTENSIONS:
        raise HTTPException(status_code=415, detail='Unsupported format. Supported: ' + ', '.join(sorted(context.SUPPORTED_EXTENSIONS)))
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail='Uploaded file is empty')
    if len(raw) > context._MAX_RESUME_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f'File exceeds {context._MAX_RESUME_UPLOAD_BYTES // (1024 * 1024)}MB')
    # Keep the original upload under <DataDir>/uploads/ so backups and
    # restores can cover it; parsing still happens on a temp copy.
    upload_dir = resolve_upload_dir()
    upload_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename).name or f'resume{suffix}'
    stored_path = upload_dir / f'{int(time.time())}-{safe_name}'
    stored_path.write_bytes(raw)
    try:
        with tempfile.TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / f'resume{suffix}'
            path.write_bytes(raw)
            text = context.extract_text(path)
    except context.FileParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    text = text.strip()
    if not text:
        raise HTTPException(status_code=422, detail='No readable text found in the uploaded file')
    return {
        'filename': filename,
        'title': context._derive_title(text),
        'content': text,
        'sections': context.structured_resume_sections(text),
        'size': len(raw),
        'stored_upload': str(stored_path),
    }

# in_use（B7 遗留的「当前主简历」徽标）：被至少一个岗位钉住
# （workbench_resume_id）即「使用中」——存储层没有 is_primary 概念，
# 用引用事实代替产品级决策。
# 注意：docstring 是 OpenAPI description 的来源，保持单行与快照一致；
# 详细口径写在这里而不是 docstring 里。
@router.get('/api/master-resumes')
def list_master_resumes(
    user: dict[str, Any]=Depends(get_current_user),
    include_variants: bool = False,
):
    """Return the current user's master resumes (default: canonical only)."""
    resumes = context._resumes.list_master_resumes(
        user['user_id'], include_variants=include_variants
    )
    pinned = context._jobs.pinned_resume_ids(user['user_id'])
    for resume in resumes:
        resume['in_use'] = resume['resume_id'] in pinned
    return resumes

@router.get('/api/master-resumes/{resume_id}')
def get_master_resume(resume_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Return one master resume, dropping dangling diagnosis job references."""
    resume = context._resumes.get_master_resume(user['user_id'], resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    job_id = resume.get('latest_diagnosis_job_id')
    if job_id and context._registry.snapshot(job_id, tenant_id=user['user_id']) is None:
        cleared = context._resumes.clear_latest_diagnosis_job(
            user['user_id'], resume_id
        )
        if cleared is not None:
            resume = cleared
    return resume

@router.post('/api/master-resumes/{resume_id}/diagnose', status_code=202)
def diagnose_master_resume(resume_id: str, request: Request, user: dict[str, Any]=Depends(get_current_user)):
    """Queue an independent no-JD diagnosis for one master resume."""
    context._enforce_rate_limit(request, context._analyze_rate_limiter)
    # P1-1：_queue_job 内部会原子预留每日 cap 名额，这里只做非预留预检。
    context.check_daily_llm_cap(user['user_id'])
    resume = context._resumes.get_master_resume(user['user_id'], resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    if not (resume.get('content') or '').strip():
        raise HTTPException(status_code=422, detail='Resume content is empty; edit it before diagnosing')
    payload = {'resume_text': resume['content'], 'jd_text': None, 'run_eval': False, 'diagnosis': True, 'master_resume_id': resume_id}
    job_id = context._queue_job(user, payload)
    context._resumes.set_latest_diagnosis_job(user['user_id'], resume_id, job_id)
    return {'job_id': job_id, 'status': 'queued'}

@router.post('/api/master-resumes/{resume_id}/profile/extract')
def extract_resume_profile_endpoint(
    resume_id: str, user: dict[str, Any] = Depends(get_current_user)
):
    """LLM-extract the structured profile (网申回填数据源）。

    与 diagnosis 不同：这是同步调用（单次结构化抽取），任务小且前端
    需要立即拿到结果渲染档案面板。
    """
    context.enforce_daily_llm_cap(user['user_id'])
    return context.extract_resume_profile(user, resume_id)


@router.get('/api/master-resumes/{resume_id}/profile')
def get_resume_profile(
    resume_id: str, user: dict[str, Any] = Depends(get_current_user)
):
    """Return the stored structured profile plus staleness flag."""
    resume = context._resumes.get_master_resume(user['user_id'], resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    profile = resume.get('profile')
    return {
        'profile': profile,
        'resume_updated_at': resume.get('updated_at'),
    }


@router.patch('/api/master-resumes/{resume_id}/profile')
def edit_resume_profile(
    resume_id: str,
    req: ResumeProfileEditRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Manually edit the structured profile (model 标 manual-edit）。"""
    resume = context._resumes.get_master_resume(user['user_id'], resume_id)
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    import hashlib as _hashlib

    content = resume.get('content') or ''
    saved = context._resumes.save_resume_profile(
        user['user_id'],
        resume_id,
        req.profile.model_dump(),
        # 手动编辑基于当前内容：保持与内容的绑定关系（sha 照内容算），
        # 内容未变则不 stale，变了照常提示重抽。
        _hashlib.sha256(content.strip().encode('utf-8')).hexdigest(),
        'manual-edit',
    )
    if saved is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    return {'profile': saved['profile']}


@router.patch('/api/master-resumes/{resume_id}')
def update_master_resume(resume_id: str, req: MasterResumeUpdateRequest, user: dict[str, Any]=Depends(get_current_user)):
    """Append a new version to a master resume."""
    resume = _resume_or_404(resume_id, user)
    _assert_not_variant(resume)
    try:
        resume = context._resumes.update_master_resume(
            user['user_id'], resume_id, req.content
        )
    except context.UserStoreError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    try:
        context._resumes_service.sync_after_source_change(
            user['user_id'], resume_id
        )
    except Exception:
        pass
    return resume

@router.post('/api/master-resumes/{resume_id}/rollback')
def rollback_master_resume(resume_id: str, req: MasterResumeRollbackRequest, user: dict[str, Any]=Depends(get_current_user)):
    """Point a master resume back at an existing version."""
    resume = _resume_or_404(resume_id, user)
    _assert_not_variant(resume)
    resume = context._resumes.rollback_master_resume(user['user_id'], resume_id, req.version)
    if resume is None:
        raise HTTPException(status_code=404, detail='Master resume not found')
    try:
        context._resumes_service.sync_after_source_change(
            user['user_id'], resume_id
        )
    except Exception:
        pass
    return resume

@router.delete('/api/master-resumes/{resume_id}', status_code=204)
def delete_master_resume(resume_id: str, user: dict[str, Any]=Depends(get_current_user)):
    """Delete a master resume and its version history."""
    resume = _resume_or_404(resume_id, user)
    if resume.get("kind") == "variant":
        # Variant carriers are soft-archived: deleting them must keep the
        # source resume and the variant version history intact.
        context._resumes.archive_resume_variant(user['user_id'], resume_id)
        return None
    variant_ids = context._resumes.list_variant_ids_for_source(
        user['user_id'], resume_id
    )
    if variant_ids:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "source_in_use",
                "reason": "该主简历被方向版本引用，请先解绑或归档",
                "fields": {"variant_ids": variant_ids},
            },
        )
    if not context._resumes.delete_master_resume(user['user_id'], resume_id):
        raise HTTPException(status_code=404, detail='Master resume not found')
    return None


def _map_resume_library_error(exc: Exception):
    if isinstance(exc, ResumeLibraryError):
        raise _library_error(exc) from exc
    if isinstance(exc, context.UserStoreError):
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    raise exc


# ---------------------------------------------------------------------------
# Resume library: tenant-scoped directions
# ---------------------------------------------------------------------------

@router.get('/api/resume-directions')
def list_resume_directions(
    user: dict[str, Any] = Depends(get_current_user),
    include_archived: bool = False,
):
    """Return the current user's resume directions."""
    return context._resumes_service.list_resume_directions(
        user['user_id'], include_archived=include_archived
    )


@router.post('/api/resume-directions', status_code=201)
def create_resume_direction(
    req: ResumeDirectionCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Create a customizable resume direction."""
    try:
        return context._resumes_service.create_resume_direction(
            user['user_id'], req.name, req.description
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.get('/api/resume-directions/catalog')
def resume_direction_catalog(
    user: dict[str, Any] = Depends(get_current_user),
):
    """Shared direction vocabulary/templates plus the tenant's own labels.

    The version library and the strategy layer both read this catalog, so the
    built-in list lives in one backend module and tenant-created directions
    extend it without a second frontend-only vocabulary.
    """
    custom = context._resumes.list_resume_directions(user['user_id'])
    names = list(DIRECTION_VOCABULARY)
    for item in custom:
        name = str(item.get('name') or '').strip()
        if name and name not in names:
            names.append(name)
    return {
        'vocabulary': names,
        'templates': [dict(item) for item in DIRECTION_TEMPLATES],
        'directions': custom,
    }


@router.post('/api/resume-directions/match')
def match_resume_directions(
    req: ResumeDirectionMatchRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Pre-select active directions for an imported resume, with reasons."""
    return context._resumes_service.match_resume_directions(
        user['user_id'], req.content
    )


@router.put('/api/resume-directions/order')
def reorder_resume_directions(
    req: ResumeDirectionOrderRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Persist the full active direction order for this tenant."""
    try:
        return context._resumes_service.reorder_resume_directions(
            user['user_id'], req.direction_ids
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.patch('/api/resume-directions/{direction_id}')
def update_resume_direction(
    direction_id: str,
    req: ResumeDirectionUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Rename, re-describe, or archive/restore one direction."""
    changes: dict[str, Any] = {}
    if req.name is not None:
        changes['name'] = req.name
    if req.description is not None:
        changes['description'] = req.description
    if req.archived is not None:
        changes['archived'] = req.archived
    try:
        return context._resumes_service.update_resume_direction(
            user['user_id'], direction_id, changes
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.delete('/api/resume-directions/{direction_id}', status_code=204)
def delete_resume_direction(
    direction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Soft-archive a direction; referenced variants stay readable."""
    try:
        context._resumes_service.update_resume_direction(
            user['user_id'], direction_id, {'archived': True}
        )
    except Exception as exc:
        _map_resume_library_error(exc)
    return None


# ---------------------------------------------------------------------------
# Resume library: variants
# ---------------------------------------------------------------------------

@router.get('/api/resume-variants')
def list_resume_variants(
    user: dict[str, Any] = Depends(get_current_user),
    include_archived: bool = False,
):
    """Return the current user's resume variants."""
    return context._resumes_service.list_resume_variants(
        user['user_id'], include_archived=include_archived
    )


@router.post('/api/resume-variants', status_code=201)
def create_resume_variant(
    req: ResumeVariantCreateRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Create a variant pinned to one explicit source master resume."""
    try:
        return context._resumes_service.create_resume_variant(
            user['user_id'],
            direction_id=req.direction_id,
            source_resume_id=req.source_resume_id,
            name=req.name,
            selected_projects=(
                [item.model_dump() for item in req.selected_projects]
                if req.selected_projects is not None
                else None
            ),
            project_rules=(
                [item.model_dump() for item in req.project_rules]
                if req.project_rules is not None
                else None
            ),
            strategy_presets=req.strategy_presets,
            sync_mode=req.sync_mode,
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.get('/api/resume-variants/{variant_id}')
def get_resume_variant(
    variant_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Return one variant with available projects and render summary."""
    try:
        return context._resumes_service.get_resume_variant_detail(
            user['user_id'], variant_id
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.patch('/api/resume-variants/{variant_id}')
def update_resume_variant(
    variant_id: str,
    req: ResumeVariantUpdateRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Update variant configuration only; body edits are read-only."""
    changes: dict[str, Any] = {}
    if req.name is not None:
        changes['name'] = req.name
    if req.direction_id is not None:
        changes['direction_id'] = req.direction_id
    if req.selected_projects is not None:
        changes['selected_projects'] = [
            item.model_dump() for item in req.selected_projects
        ]
    if req.project_rules is not None:
        changes['project_rules'] = [
            item.model_dump() for item in req.project_rules
        ]
    if req.strategy_presets is not None:
        changes['strategy_presets'] = req.strategy_presets
    if req.sync_mode is not None:
        changes['sync_mode'] = req.sync_mode
    try:
        return context._resumes_service.update_resume_variant_config(
            user['user_id'], variant_id, changes
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.post('/api/resume-variants/{variant_id}/sync')
def sync_resume_variant(
    variant_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Run a local deterministic sync (idempotent, no LLM)."""
    try:
        return context._resumes_service.sync_resume_variant(
            user['user_id'], variant_id
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.post('/api/resume-variants/{variant_id}/rebind-source')
def rebind_resume_variant(
    variant_id: str,
    req: ResumeVariantRebindRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Explicitly switch the source resume; unmatched keys need review."""
    try:
        return context._resumes_service.rebind_resume_variant(
            user['user_id'], variant_id, req.source_resume_id
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.post('/api/resume-variants/{variant_id}/detach-source')
def detach_resume_variant(
    variant_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Detach the source, keeping the last synced content and history."""
    try:
        return context._resumes_service.detach_resume_variant(
            user['user_id'], variant_id
        )
    except Exception as exc:
        _map_resume_library_error(exc)


@router.delete('/api/resume-variants/{variant_id}', status_code=204)
def delete_resume_variant(
    variant_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Soft-archive a variant; the source resume and history stay intact."""
    try:
        archived = context._resumes.archive_resume_variant(
            user['user_id'], variant_id
        )
        if not archived:
            raise ResumeLibraryError(
                "variant_not_found", "Variant not found", status_code=404
            )
    except Exception as exc:
        _map_resume_library_error(exc)
    return None


@router.get('/api/master-resumes/{resume_id}/projects')
def get_resume_projects(
    resume_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Return deterministic project entries for one master resume."""
    try:
        return context._resumes_service.resume_projects_payload(
            user['user_id'], resume_id
        )
    except Exception as exc:
        _map_resume_library_error(exc)

