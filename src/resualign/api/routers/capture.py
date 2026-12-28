"""Bookmarklet capture → staged snapshot → confirm → library job (RA-INTAKE-1).

``POST /api/capture`` is the only endpoint exposed to the bookmarklet: it is
loopback-only and requires the pairing token generated in workbench settings.
Everything after staging (read, analyze, confirm, cancel) runs inside the
workbench under the normal user auth and is tenant-scoped.
"""

from __future__ import annotations

import json
import logging
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request

from ... import capture_analyzer
from ...app.context import context
from ...cache import content_sha256
from ...engine.llm import _structured_or_json
from ...job_library import _normalize_source_url, _parse_salary_text
from ...llm_usage import llm_tenant_context
from ...schema_registry import CaptureParseSchema
from ..deps import get_capture_user, get_current_user
from ..schemas import CaptureConfirmRequest, CaptureRequest

logger = logging.getLogger(__name__)
router = APIRouter()

CAPTURE_TEXT_MAX = 100_000
CAPTURE_TITLE_MAX = 200
CAPTURE_URL_MAX = 2_000
CAPTURE_SIGNALS_MAX_CHARS = 50_000


def _field_value(fields: dict[str, Any], name: str) -> str:
    field = fields.get(name) if isinstance(fields, dict) else None
    if isinstance(field, dict):
        return str(field.get("value") or "").strip()
    return str(field or "").strip()


def _snapshot_payload(
    snapshot: dict[str, Any],
    *,
    include_text: bool = False,
    duplicates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    parsed = snapshot.get("parsed") if isinstance(snapshot.get("parsed"), dict) else {}
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    payload: dict[str, Any] = {
        "capture_id": snapshot["capture_id"],
        "status": snapshot["status"],
        "source": snapshot.get("source") or "capture",
        "url": snapshot.get("url") or "",
        "page_title": snapshot.get("page_title") or "",
        "text_length": len(snapshot.get("raw_text") or ""),
        "job_id": snapshot.get("job_id"),
        "created_at": snapshot.get("created_at"),
        "updated_at": snapshot.get("updated_at"),
        "fields": fields,
        "low_confidence_fields": capture_analyzer.low_confidence_fields(fields),
        "llm_status": parsed.get("llm_status") or "pending",
        "llm_error": parsed.get("llm_error") or "",
        "duplicates": duplicates or [],
    }
    if include_text:
        payload["raw_text"] = snapshot.get("raw_text") or ""
    if snapshot.get("confirmed") is not None:
        payload["confirmed"] = snapshot.get("confirmed")
    return payload


def _duplicate_hints(
    tenant_id: str, snapshot: dict[str, Any]
) -> list[dict[str, Any]]:
    if snapshot.get("status") != "pending":
        return []
    parsed = snapshot.get("parsed") if isinstance(snapshot.get("parsed"), dict) else {}
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}
    title = (
        _field_value(fields, "title")
        or str(snapshot.get("page_title") or "").strip()
    )
    company = _field_value(fields, "company")
    return context._jobs.find_duplicate_hints(
        tenant_id,
        source_url=snapshot.get("url"),
        company=company,
        title=title,
    )


def _valid_http_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme.lower() in ("http", "https") and bool(parts.netloc)


def _capture_model_name() -> str:
    try:
        config = context.build_config()
    except Exception:  # noqa: BLE001 - cache key falls back safely
        return "default"
    return str(getattr(config, "model", "") or "default")


def _release_unused_reservation(tenant_id: str, calls_before: int) -> None:
    try:
        usage = context._llm_usage.get_usage(tenant_id)
        if usage["calls"] == calls_before and usage["reserves"] > 0:
            context._llm_usage.release_call(tenant_id)
    except Exception:  # noqa: BLE001 - accounting must not mask a result
        logger.exception("Failed to release capture LLM reservation")


def _capture_llm_call(user: dict[str, Any]) -> Any:
    """Build the one-shot LLM callable guarded by the daily call cap."""
    tenant_id = user["user_id"]

    def _call(prompt: str, text: str, requested_model: str = "") -> Any:
        calls_before = context._llm_usage.get_usage(tenant_id)["calls"]
        cap = context._settings_store.get_settings(tenant_id).get(
            "daily_llm_cap"
        )
        reserved = False
        if cap is not None:
            context.enforce_daily_llm_cap(tenant_id)
            reserved = True
        try:
            config = context.build_config()
            model = str(
                getattr(config, "model", "") or requested_model or "default"
            )
            with llm_tenant_context(tenant_id):
                with context.OpenAIClient(
                    config, timeout=45.0, max_tokens=1200
                ) as client:
                    return _structured_or_json(
                        client,
                        prompt,
                        text,
                        CaptureParseSchema,
                        model=requested_model or model,
                    )
        except Exception:
            if reserved:
                _release_unused_reservation(tenant_id, calls_before)
            raise

    return _call


def _load_snapshot(tenant_id: str, capture_id: str) -> dict[str, Any]:
    snapshot = context._capture_store.get_snapshot(tenant_id, capture_id)
    if snapshot is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "capture_not_found",
                "reason": "捕获快照不存在或无权访问",
            },
        )
    return snapshot


@router.post("/api/capture")
def create_capture(
    req: CaptureRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_capture_user),
):
    """Stage the raw page snapshot (no LLM call yet)."""
    context._enforce_rate_limit(request, context._import_rate_limiter)
    text = (req.text or "").strip()
    if not text:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "empty_text",
                "reason": "捕获正文为空：当前页面没有可见文本，或选区为空",
                "action": "请先选中岗位描述正文再点击书签，或滚动页面让正文可见",
            },
        )
    if len(text) > CAPTURE_TEXT_MAX:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "text_too_long",
                "reason": (
                    f"捕获正文超过 {CAPTURE_TEXT_MAX} 字上限"
                    f"（当前 {len(text)} 字）"
                ),
                "action": "请只选中岗位描述正文后重试",
            },
        )
    url = (req.url or "").strip()
    if not url:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "missing_url",
                "reason": "缺少页面 URL",
                "action": "请从浏览器地址栏正常打开的岗位页面点击书签",
            },
        )
    if len(url) > CAPTURE_URL_MAX:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "url_too_long",
                "reason": f"页面 URL 超过 {CAPTURE_URL_MAX} 字符上限",
            },
        )
    if not _valid_http_url(url):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_url",
                "reason": "页面 URL 必须是 http(s) 地址",
                "action": "请刷新岗位页面后重新点击书签",
            },
        )
    page_title = (req.title or "").strip()[:CAPTURE_TITLE_MAX]
    baseline = capture_analyzer.deterministic_capture_parse(
        text, page_title=page_title
    )
    snapshot = context._capture_store.create_snapshot(
        user["user_id"],
        url=url,
        page_title=page_title,
        raw_text=text,
        raw_sha256=content_sha256(text),
        parsed={
            "fields": baseline,
            "llm_status": "pending",
            "llm_error": "",
        },
    )
    logger.info(
        "capture staged capture_id=%s tenant=%s chars=%d",
        snapshot["capture_id"],
        user["user_id"],
        len(text),
    )
    return _snapshot_payload(snapshot)


@router.get("/api/capture/{capture_id}")
def get_capture(
    capture_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    snapshot = _load_snapshot(user["user_id"], capture_id)
    return _snapshot_payload(
        snapshot,
        include_text=True,
        duplicates=_duplicate_hints(user["user_id"], snapshot),
    )


@router.post("/api/capture/{capture_id}/analyze")
def analyze_capture(
    capture_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Run the deterministic + at-most-one LLM parse for a pending capture.

    Failures (quota, transport, no node) degrade to editable baseline fields
    with a readable reason; they never block manual confirmation.
    """
    snapshot = _load_snapshot(user["user_id"], capture_id)
    if snapshot["status"] != "pending":
        return _snapshot_payload(snapshot, include_text=True)
    parsed = snapshot.get("parsed") if isinstance(snapshot.get("parsed"), dict) else {}
    if parsed.get("llm_status") == "ok":
        return _snapshot_payload(
            snapshot,
            include_text=True,
            duplicates=_duplicate_hints(user["user_id"], snapshot),
        )
    result = capture_analyzer.analyze_capture(
        snapshot["raw_text"],
        page_title=snapshot["page_title"],
        llm_call=_capture_llm_call(user),
        cache=getattr(context, "_cache", None),
        tenant=user["user_id"],
        model=_capture_model_name(),
    )
    updated = context._capture_store.update_parsed(
        user["user_id"],
        capture_id,
        {
            "fields": result["parsed"],
            "llm_status": result["llm_status"],
            "llm_error": result["llm_error"],
        },
    )
    updated = updated or snapshot
    return _snapshot_payload(
        updated,
        include_text=True,
        duplicates=_duplicate_hints(user["user_id"], updated),
    )


@router.post("/api/capture/{capture_id}/confirm")
def confirm_capture(
    capture_id: str,
    req: CaptureConfirmRequest,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Create the library job only after explicit confirmation."""
    tenant_id = user["user_id"]
    snapshot = _load_snapshot(tenant_id, capture_id)
    if snapshot["status"] == "confirmed":
        job = (
            context._jobs.get_job(tenant_id, snapshot["job_id"])
            if snapshot.get("job_id")
            else None
        )
        return {
            "status": "confirmed",
            "capture_id": capture_id,
            "job_id": snapshot.get("job_id"),
            "job": job,
            "already_confirmed": True,
        }
    if snapshot["status"] == "canceled":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "capture_canceled",
                "reason": "该捕获已取消，不能入库",
                "action": "请在原页面重新点击捕获书签",
            },
        )

    parsed = snapshot.get("parsed") if isinstance(snapshot.get("parsed"), dict) else {}
    fields = parsed.get("fields") if isinstance(parsed.get("fields"), dict) else {}

    def _pick(attr: str | None, field_name: str) -> str:
        if attr is not None:
            return str(attr).strip()
        return _field_value(fields, field_name)

    title = _pick(req.title, "title") or (snapshot.get("page_title") or "").strip()
    if not title:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "title_required",
                "reason": "岗位名称不能为空",
                "action": "请填写岗位名称后再确认入库",
            },
        )
    if len(title) > CAPTURE_TITLE_MAX:
        title = title[:CAPTURE_TITLE_MAX]
    company = _pick(req.company, "company")
    location = _pick(req.location, "location")
    jd_text = (
        snapshot["raw_text"] if req.jd_text is None else str(req.jd_text)
    ).strip()
    if not jd_text:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "jd_text_required",
                "reason": "JD 正文不能为空",
                "action": "请保留或补全岗位描述正文后再确认入库",
            },
        )
    if len(jd_text) > CAPTURE_TEXT_MAX:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "text_too_long",
                "reason": f"JD 正文超过 {CAPTURE_TEXT_MAX} 字上限",
                "action": "请精简内容后再确认入库",
            },
        )
    salary_min = req.salary_min
    salary_max = req.salary_max
    salary_text = (
        req.salary_text.strip()
        if req.salary_text is not None
        else _field_value(fields, "salary_text")
    )
    if salary_min is None and salary_max is None:
        salary_min, salary_max = _parse_salary_text(salary_text)
    if (
        salary_min is not None
        and salary_max is not None
        and salary_min > salary_max
    ):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_salary_range",
                "reason": "最低薪资不能高于最高薪资",
            },
        )

    signals_in = req.signals if isinstance(req.signals, dict) else {}

    def _signal_values(name: str) -> list[str]:
        raw_items = (
            signals_in.get(name)
            if name in signals_in
            else fields.get(name) or []
        )
        if not isinstance(raw_items, (list, tuple)):
            return []
        values: list[str] = []
        for item in raw_items:
            text = (
                item.get("text")
                if isinstance(item, dict)
                else item
            )
            cleaned = str(text or "").strip()
            if cleaned and cleaned not in values:
                values.append(cleaned)
        return values[:8]

    def _scalar_edit(attr: str | None, signal_key: str, field_name: str) -> str:
        if attr is not None:
            return str(attr).strip()
        if signal_key in signals_in and isinstance(signals_in.get(signal_key), str):
            return str(signals_in.get(signal_key) or "").strip()
        return _field_value(fields, field_name)

    education = _scalar_edit(req.education, "education", "education")
    graduation = _scalar_edit(req.graduation, "graduation", "graduation")
    signals = {
        "responsibilities": _signal_values("responsibilities"),
        "requirements": _signal_values("requirements"),
        "education": education,
        "graduation": graduation,
    }
    if len(json.dumps(signals, ensure_ascii=False)) > CAPTURE_SIGNALS_MAX_CHARS:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "signals_too_large",
                "reason": "解析信号内容过大",
                "action": "请精简职责/要求条目后重试",
            },
        )

    url = (snapshot.get("url") or "").strip()
    hints = context._jobs.find_duplicate_hints(
        tenant_id,
        source_url=url,
        company=company,
        title=title,
    )
    if hints and not req.force:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "duplicate_jobs",
                "reason": "发现疑似重复岗位，请选择打开已有岗位或仍新建",
                "candidates": hints,
                "action": "打开已有岗位，或选择仍新建",
            },
        )

    normalized_url = _normalize_source_url(url)
    if req.force:
        dedupe_key = f"capture:{capture_id}"
    elif normalized_url:
        dedupe_key = f"url:{normalized_url}"
    else:
        dedupe_key = f"capture:{capture_id}"
    job_functions, seniorities = context._settings_vocabulary(tenant_id)
    try:
        job = context._jobs.create_job(
            tenant_id=tenant_id,
            title=title,
            jd_text=jd_text,
            company=company or None,
            location=location or None,
            salary_min=salary_min,
            salary_max=salary_max,
            salary_currency=(req.salary_currency or "CNY"),
            source_type="capture",
            source_url=url or None,
            job_function=req.job_function,
            seniority=req.seniority,
            status="draft",
            classification_pending=1,
            dedupe_key=dedupe_key,
            allow_duplicate=True,
            allowed_job_functions=job_functions,
            allowed_seniorities=seniorities,
        )
    except context.UserStoreError as exc:
        if "Duplicate job" in str(exc):
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "duplicate_jobs",
                    "reason": "发现重复岗位，请打开已有岗位或选择仍新建",
                },
            ) from exc
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    confirmed = {
        "title": title,
        "company": company,
        "location": location,
        "salary_text": salary_text,
        "salary_min": salary_min,
        "salary_max": salary_max,
        "salary_currency": req.salary_currency or "CNY",
        "education": education,
        "graduation": graduation,
        "responsibilities": signals["responsibilities"],
        "requirements": signals["requirements"],
        "jd_text": jd_text,
        "signals": signals,
        "fields": fields,
        "source_url": url,
        "force": bool(req.force),
    }
    context._capture_store.mark_confirmed(
        tenant_id,
        capture_id,
        job_id=job["job_id"],
        confirmed=confirmed,
    )
    logger.info(
        "capture confirmed capture_id=%s job_id=%s tenant=%s",
        capture_id,
        job["job_id"],
        tenant_id,
    )
    return {
        "status": "created",
        "capture_id": capture_id,
        "job_id": job["job_id"],
        "job": job,
    }


@router.post("/api/capture/{capture_id}/cancel")
def cancel_capture(
    capture_id: str,
    user: dict[str, Any] = Depends(get_current_user),
):
    """Discard a pending capture; no library job is created."""
    snapshot = _load_snapshot(user["user_id"], capture_id)
    if snapshot["status"] == "confirmed":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "capture_already_confirmed",
                "reason": "该捕获已确认入库，不能取消",
            },
        )
    if snapshot["status"] != "canceled":
        snapshot = (
            context._capture_store.mark_canceled(user["user_id"], capture_id)
            or snapshot
        )
    return {
        "capture_id": capture_id,
        "status": snapshot["status"],
        "job_id": snapshot.get("job_id"),
    }
