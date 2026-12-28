"""Tenant-scoped staging store for captured job-page snapshots (RA-INTAKE-1).

The bookmarklet POSTs a page title, URL, and raw visible text. The snapshot
lives here until the user confirms it on the workbench confirmation page; only
then does a ``library_jobs`` row get created. Confirm and cancel are explicit
so a canceled capture never leaves a half-built job behind.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Optional

from .store_base import _SqliteStore

_CAPTURE_SCHEMA = """
CREATE TABLE IF NOT EXISTS capture_snapshots (
    capture_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'capture',
    url TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    raw_text TEXT NOT NULL,
    raw_sha256 TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    parsed_json TEXT NOT NULL DEFAULT '{}',
    confirmed_json TEXT,
    job_id TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_capture_snapshots_tenant
    ON capture_snapshots(tenant_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_capture_snapshots_job
    ON capture_snapshots(tenant_id, job_id);
"""


def _load_json(value: Any) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


class CaptureStore(_SqliteStore):
    """Persist raw capture snapshots, scoped by tenant."""

    SCHEMA_SQL = _CAPTURE_SCHEMA

    def _ensure_initialized(self) -> None:
        super()._ensure_initialized(_CAPTURE_SCHEMA)

    @staticmethod
    def _row_to_snapshot(row: Any) -> dict[str, Any]:
        parsed = _load_json(row["parsed_json"])
        return {
            "capture_id": row["capture_id"],
            "tenant_id": row["tenant_id"],
            "source": row["source"],
            "url": row["url"],
            "page_title": row["page_title"],
            "raw_text": row["raw_text"],
            "raw_sha256": row["raw_sha256"],
            "status": row["status"],
            "parsed": parsed if isinstance(parsed, dict) else {},
            "confirmed": _load_json(row["confirmed_json"]),
            "job_id": row["job_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_snapshot(
        self,
        tenant_id: str,
        *,
        url: str,
        page_title: str,
        raw_text: str,
        raw_sha256: str,
        parsed: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Insert one pending snapshot and return the stored row."""
        capture_id = uuid.uuid4().hex
        now = time.time()
        payload = json.dumps(parsed or {}, ensure_ascii=False)
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO capture_snapshots ("
                    "capture_id, tenant_id, source, url, page_title, raw_text, "
                    "raw_sha256, status, parsed_json, created_at, updated_at"
                    ") VALUES (?, ?, 'capture', ?, ?, ?, ?, 'pending', ?, ?, ?)",
                    (
                        capture_id,
                        tenant_id,
                        url,
                        page_title,
                        raw_text,
                        raw_sha256,
                        payload,
                        now,
                        now,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM capture_snapshots WHERE capture_id = ?",
                    (capture_id,),
                ).fetchone()
        return self._row_to_snapshot(row)

    def get_snapshot(
        self, tenant_id: str, capture_id: str
    ) -> Optional[dict[str, Any]]:
        """Return one snapshot for its owning tenant, else None."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM capture_snapshots "
                    "WHERE tenant_id = ? AND capture_id = ?",
                    (tenant_id, capture_id),
                ).fetchone()
        return self._row_to_snapshot(row) if row else None

    def update_parsed(
        self,
        tenant_id: str,
        capture_id: str,
        parsed: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        """Replace the parsed payload for a pending snapshot."""
        now = time.time()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "UPDATE capture_snapshots SET parsed_json = ?, updated_at = ? "
                    "WHERE tenant_id = ? AND capture_id = ? "
                    "AND status = 'pending'",
                    (
                        json.dumps(parsed or {}, ensure_ascii=False),
                        now,
                        tenant_id,
                        capture_id,
                    ),
                )
        return self.get_snapshot(tenant_id, capture_id)

    def mark_confirmed(
        self,
        tenant_id: str,
        capture_id: str,
        *,
        job_id: str,
        confirmed: dict[str, Any] | None = None,
    ) -> Optional[dict[str, Any]]:
        """Attach the created job to the snapshot (pending → confirmed)."""
        now = time.time()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "UPDATE capture_snapshots SET status = 'confirmed', "
                    "job_id = ?, confirmed_json = ?, updated_at = ? "
                    "WHERE tenant_id = ? AND capture_id = ? "
                    "AND status = 'pending'",
                    (
                        job_id,
                        json.dumps(confirmed or {}, ensure_ascii=False),
                        now,
                        tenant_id,
                        capture_id,
                    ),
                )
        return self.get_snapshot(tenant_id, capture_id)

    def mark_canceled(
        self, tenant_id: str, capture_id: str
    ) -> Optional[dict[str, Any]]:
        """Mark a pending snapshot canceled; no job is ever created for it."""
        now = time.time()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "UPDATE capture_snapshots SET status = 'canceled', "
                    "updated_at = ? WHERE tenant_id = ? AND capture_id = ? "
                    "AND status = 'pending'",
                    (now, tenant_id, capture_id),
                )
        return self.get_snapshot(tenant_id, capture_id)

    def find_by_job(
        self, tenant_id: str, job_id: str
    ) -> Optional[dict[str, Any]]:
        """Return the capture snapshot linked to a library job, if any."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM capture_snapshots "
                    "WHERE tenant_id = ? AND job_id = ? "
                    "ORDER BY created_at DESC LIMIT 1",
                    (tenant_id, job_id),
                ).fetchone()
        return self._row_to_snapshot(row) if row else None
