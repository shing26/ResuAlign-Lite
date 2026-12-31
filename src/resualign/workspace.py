"""SQLite-backed user identity and tenant session store."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Optional

from .store_base import UserStoreError, _SqliteStore


class ResumeLibraryError(Exception):
    """Tenant-scoped resume-library business error with a stable API code."""

    def __init__(self, code: str, reason: str, status_code: int = 409) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason
        self.status_code = status_code


TOKEN_TTL_SECONDS = 30 * 24 * 60 * 60

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id TEXT PRIMARY KEY,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(user_id),
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
"""

_MASTER_RESUME_SCHEMA = """
CREATE TABLE IF NOT EXISTS master_resumes (
    resume_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    title TEXT NOT NULL,
    current_version INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    latest_diagnosis_job_id TEXT,
    latest_diagnosis_json TEXT,
    latest_diagnosis_source_hash TEXT,
    profile_json TEXT,
    profile_source_sha256 TEXT,
    profile_model TEXT
);
CREATE TABLE IF NOT EXISTS resume_versions (
    version_id TEXT PRIMARY KEY,
    resume_id TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    content TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(resume_id, version)
);
CREATE INDEX IF NOT EXISTS idx_resume_versions_resume
    ON resume_versions(resume_id);
CREATE TABLE IF NOT EXISTS resume_directions (
    direction_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL,
    archived_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_resume_directions_active_name
    ON resume_directions(tenant_id, name COLLATE NOCASE)
    WHERE archived_at IS NULL;
CREATE TABLE IF NOT EXISTS resume_variants (
    resume_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    direction_id TEXT NOT NULL,
    source_resume_id TEXT,
    selected_projects_json TEXT NOT NULL DEFAULT '[]',
    project_rules_json TEXT NOT NULL DEFAULT '[]',
    strategy_presets_json TEXT NOT NULL DEFAULT '{}',
    sync_mode TEXT NOT NULL DEFAULT 'auto',
    source_version INTEGER,
    source_sha256 TEXT,
    last_synced_at REAL,
    sync_state TEXT NOT NULL DEFAULT 'current',
    sync_error TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    archived_at REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_resume_variants_active_direction
    ON resume_variants(tenant_id, direction_id)
    WHERE archived_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_resume_variants_source
    ON resume_variants(tenant_id, source_resume_id);
"""

_APPLICATION_SCHEMA = """
CREATE TABLE IF NOT EXISTS applications (
    application_id TEXT PRIMARY KEY,
    tenant_id TEXT NOT NULL,
    title TEXT NOT NULL,
    master_resume_id TEXT NOT NULL,
    resume_version INTEGER NOT NULL,
    resume_snapshot TEXT NOT NULL,
    jd_text TEXT,
    jd_url TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    latest_job_id TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_applications_tenant ON applications(tenant_id);
"""

APPLICATION_STATUSES = (
    "draft",
    "applied",
    "interview",
    "offer",
    "rejected",
    "withdrawn",
    "running",
    "queued",
    "succeeded",
    "failed",
    "canceled",
)

_APPLICATION_STATUS_ALIASES = {
    "未投递": "draft",
    "已投递": "applied",
    "面试中": "interview",
    "已拿Offer": "offer",
    "放弃": "withdrawn",
    "拒信": "rejected",
}


def application_status_canonical(status: str) -> str:
    """Map a stored application status into the unified state model."""
    value = str(status or "").strip()
    return _APPLICATION_STATUS_ALIASES.get(value, value)


class UserStore(_SqliteStore):
    """Thread-safe user and session store persisted in SQLite."""

    def __init__(
        self,
        db_path: str | Path | None = None,
        clock: callable = time.time,
        token_ttl: float = TOKEN_TTL_SECONDS,
    ) -> None:
        super().__init__(db_path)
        self._clock = clock
        self._token_ttl = token_ttl

    def create_user(self, email: str, password: str) -> dict[str, Any]:
        """Create a user and return a public user dict (no secrets)."""
        email = email.strip().lower()
        self._validate_email(email)
        if len(password) < 8:
            raise UserStoreError("Password must be at least 8 characters")

        salt = secrets.token_hex(16)
        password_hash = self._hash_password(password, salt)
        user_id = uuid.uuid4().hex
        now = self._clock()
        with self._lock:
            self._ensure_initialized()
            try:
                with self._connect() as conn:
                    conn.execute(
                        "INSERT INTO users ("
                        "user_id, email, password_hash, salt, created_at"
                        ") VALUES (?, ?, ?, ?, ?)",
                        (user_id, email, password_hash, salt, now),
                    )
            except sqlite3.IntegrityError as exc:
                raise UserStoreError("Email already registered") from exc
        return {"user_id": user_id, "email": email, "created_at": now}

    def login(self, email: str, password: str) -> str:
        """Verify credentials and return an opaque bearer token."""
        email = email.strip().lower()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT user_id, password_hash, salt FROM users "
                    "WHERE email = ?",
                    (email,),
                ).fetchone()
                if row is None:
                    raise UserStoreError("Invalid email or password")
                expected = self._hash_password(password, row["salt"])
                if not hmac.compare_digest(expected, row["password_hash"]):
                    raise UserStoreError("Invalid email or password")
                return self._issue_token(conn, row["user_id"])

    def user_for_token(self, token: str) -> Optional[dict[str, Any]]:
        """Return the public user for a valid unexpired token, else None."""
        now = self._clock()
        token_hash = self._token_hash(token)
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT u.user_id, u.email, u.created_at "
                    "FROM sessions s JOIN users u ON u.user_id = s.user_id "
                    "WHERE s.token_hash = ? AND s.expires_at > ?",
                    (token_hash, now),
                ).fetchone()
                if row is None:
                    return None
                return {
                    "user_id": row["user_id"],
                    "email": row["email"],
                    "created_at": row["created_at"],
                }

    def revoke_token(self, token: str) -> None:
        token_hash = self._token_hash(token)
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "DELETE FROM sessions WHERE token_hash = ?",
                    (token_hash,),
                )

    def get_or_create_personal_user(
        self,
        user_id: str = "local",
        email: str = "local@resualign.local",
    ) -> dict[str, Any]:
        """Return the deterministic local personal user, creating it lazily."""
        now = self._clock()
        salt = secrets.token_hex(16)
        password_hash = self._hash_password(secrets.token_urlsafe(24), salt)
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT user_id, email, created_at FROM users "
                    "WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                if row is not None:
                    return {
                        "user_id": row["user_id"],
                        "email": row["email"],
                        "created_at": row["created_at"],
                    }
                try:
                    conn.execute(
                        "INSERT INTO users ("
                        "user_id, email, password_hash, salt, created_at"
                        ") VALUES (?, ?, ?, ?, ?)",
                        (user_id, email, password_hash, salt, now),
                    )
                except sqlite3.IntegrityError:
                    row = conn.execute(
                        "SELECT user_id, email, created_at FROM users "
                        "WHERE user_id = ?",
                        (user_id,),
                    ).fetchone()
                    return {
                        "user_id": row["user_id"],
                        "email": row["email"],
                        "created_at": row["created_at"],
                    }
        return {"user_id": user_id, "email": email, "created_at": now}

    def _issue_token(self, conn: sqlite3.Connection, user_id: str) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, created_at, expires_at)"
            " VALUES (?, ?, ?, ?)",
            (self._token_hash(token), user_id, now, now + self._token_ttl),
        )
        return token

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=2**14,
            r=8,
            p=1,
            dklen=32,
        )
        return derived.hex()

    @staticmethod
    def _validate_email(email: str) -> None:
        if "@" not in email or len(email) < 5:
            raise UserStoreError("A valid email is required")

    def _ensure_initialized(self) -> None:
        super()._ensure_initialized(
            _SCHEMA,
            cleanup=(
                "DELETE FROM sessions WHERE expires_at <= ?",
                (self._clock(),),
            ),
        )


STRATEGY_PRESET_KEYS = (
    "max_three_projects",
    "dual_three_project",
    "reorder_keeps_content",
    "order_is_narrative",
)


class MasterResumeStore(_SqliteStore):
    """Per-tenant master resume storage with immutable version history."""

    MIGRATIONS = (
        (
            1,
            "ALTER TABLE master_resumes "
            "ADD COLUMN latest_diagnosis_job_id TEXT",
        ),
        (
            2,
            "ALTER TABLE master_resumes "
            "ADD COLUMN latest_diagnosis_json TEXT",
        ),
        (
            3,
            "ALTER TABLE master_resumes "
            "ADD COLUMN latest_diagnosis_source_hash TEXT",
        ),
        # 4: 结构化档案（网申回填的数据源）。与 diagnosis 同款三件套：
        # JSON + 内容 sha（内容变更即过期）+ 抽取所用模型。
        (
            4,
            "ALTER TABLE master_resumes "
            "ADD COLUMN profile_json TEXT; "
            "ALTER TABLE master_resumes "
            "ADD COLUMN profile_source_sha256 TEXT; "
            "ALTER TABLE master_resumes "
            "ADD COLUMN profile_model TEXT",
        ),
        # 5（RA-RESUME-LIB-1）：只新增版本库表，不改写既有主简历/历史行。
        (
            5,
            "CREATE TABLE IF NOT EXISTS resume_directions ("
            "direction_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, "
            "name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', "
            "sort_order INTEGER NOT NULL, archived_at REAL, "
            "created_at REAL NOT NULL, updated_at REAL NOT NULL); "
            "CREATE TABLE IF NOT EXISTS resume_variants ("
            "resume_id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, "
            "direction_id TEXT NOT NULL, source_resume_id TEXT, "
            "selected_projects_json TEXT NOT NULL DEFAULT '[]', "
            "project_rules_json TEXT NOT NULL DEFAULT '[]', "
            "sync_mode TEXT NOT NULL DEFAULT 'auto', "
            "source_version INTEGER, source_sha256 TEXT, "
            "last_synced_at REAL, "
            "sync_state TEXT NOT NULL DEFAULT 'current', sync_error TEXT, "
            "created_at REAL NOT NULL, updated_at REAL NOT NULL, "
            "archived_at REAL); "
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_resume_directions_active_name ON "
            "resume_directions(tenant_id, name COLLATE NOCASE) "
            "WHERE archived_at IS NULL; "
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "uq_resume_variants_active_direction ON "
            "resume_variants(tenant_id, direction_id) "
            "WHERE archived_at IS NULL; "
            "CREATE INDEX IF NOT EXISTS idx_resume_variants_source "
            "ON resume_variants(tenant_id, source_resume_id)",
        ),
        # 6 (RA-GENERIC-1): per-variant job-search strategy presets. Old rows
        # keep the DEFAULT '{}' and read as all-presets-on; no backfill UPDATE.
        (
            6,
            "ALTER TABLE resume_variants "
            "ADD COLUMN strategy_presets_json TEXT NOT NULL DEFAULT '{}'",
        ),
    )

    def create_master_resume(
        self, tenant_id: str, title: str, content: str
    ) -> dict[str, Any]:
        title = title.strip()
        if not title:
            raise UserStoreError("A resume title is required")
        if not content.strip():
            raise UserStoreError("Resume content cannot be empty")
        resume_id = uuid.uuid4().hex
        version_id = uuid.uuid4().hex
        now = self._clock()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO master_resumes ("
                    "resume_id, tenant_id, title, current_version, "
                    "created_at, updated_at, latest_diagnosis_job_id, "
                    "latest_diagnosis_json, latest_diagnosis_source_hash"
                    ") VALUES (?, ?, ?, 1, ?, ?, NULL, NULL, NULL)",
                    (resume_id, tenant_id, title, now, now),
                )
                conn.execute(
                    "INSERT INTO resume_versions ("
                    "version_id, resume_id, tenant_id, version, content, "
                    "created_at"
                    ") VALUES (?, ?, ?, 1, ?, ?)",
                    (version_id, resume_id, tenant_id, content, now),
                )
        return self.get_master_resume(tenant_id, resume_id)

    def get_master_resume(
        self, tenant_id: str, resume_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT resume_id, tenant_id, title, current_version, "
                    "created_at, updated_at, latest_diagnosis_job_id, "
                    "latest_diagnosis_json, latest_diagnosis_source_hash, "
                    "profile_json, profile_source_sha256, profile_model "
                    "FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                if row is None:
                    return None
                version_rows = conn.execute(
                    "SELECT version, content, created_at FROM resume_versions "
                    "WHERE resume_id = ? AND tenant_id = ? "
                    "ORDER BY version ASC",
                    (resume_id, tenant_id),
                ).fetchall()
                versions = [
                    {
                        "version": row["version"],
                        "content": row["content"],
                        "created_at": row["created_at"],
                    }
                    for row in version_rows
                ]
                current = next(
                    (
                        v
                        for v in versions
                        if v["version"] == row["current_version"]
                    ),
                    None,
                )
                variant_row = conn.execute(
                    "SELECT rv.*, d.name AS direction_name, "
                    "r.title AS variant_name, "
                    "r.current_version AS variant_current_version, "
                    "s.title AS source_title, "
                    "s.current_version AS source_current_version "
                    "FROM resume_variants rv "
                    "JOIN master_resumes r "
                    "ON r.resume_id = rv.resume_id "
                    "AND r.tenant_id = rv.tenant_id "
                    "LEFT JOIN resume_directions d "
                    "ON d.direction_id = rv.direction_id "
                    "AND d.tenant_id = rv.tenant_id "
                    "LEFT JOIN master_resumes s "
                    "ON s.resume_id = rv.source_resume_id "
                    "AND s.tenant_id = rv.tenant_id "
                    "WHERE rv.resume_id = ? AND rv.tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                variant = (
                    self._variant_projection(variant_row)
                    if variant_row is not None
                    else None
                )
                if variant is None:
                    source_used = conn.execute(
                        "SELECT 1 FROM resume_variants "
                        "WHERE tenant_id = ? AND source_resume_id = ? "
                        "AND archived_at IS NULL",
                        (tenant_id, resume_id),
                    ).fetchone()
                return {
                    "resume_id": row["resume_id"],
                    "title": row["title"],
                    "kind": "variant" if variant else "master",
                    "variant": variant,
                    "unclassified": variant is None and source_used is None,
                    "current_version": row["current_version"],
                    "content": current["content"] if current else "",
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                    "latest_diagnosis_job_id": row[
                        "latest_diagnosis_job_id"
                    ],
                    "latest_diagnosis": self._latest_diagnosis_for_row(
                        row, current["content"] if current else ""
                    ),
                    "diagnosis_status": self._diagnosis_for_row(
                        row, current["content"] if current else ""
                    ),
                    "profile": self._profile_for_row(
                        row, current["content"] if current else ""
                    ),
                    "versions": versions,
                }

    def list_master_resumes(
        self, tenant_id: str, *, include_variants: bool = False
    ) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT resume_id, tenant_id, title, current_version, "
                    "created_at, updated_at, latest_diagnosis_job_id, "
                    "latest_diagnosis_json, latest_diagnosis_source_hash, "
                    "profile_json, profile_source_sha256, profile_model "
                    "FROM master_resumes "
                    "WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
                variant_rows = conn.execute(
                    "SELECT rv.*, d.name AS direction_name, "
                    "r.title AS variant_name, "
                    "r.current_version AS variant_current_version, "
                    "s.title AS source_title, "
                    "s.current_version AS source_current_version "
                    "FROM resume_variants rv "
                    "JOIN master_resumes r "
                    "ON r.resume_id = rv.resume_id "
                    "AND r.tenant_id = rv.tenant_id "
                    "LEFT JOIN resume_directions d "
                    "ON d.direction_id = rv.direction_id "
                    "AND d.tenant_id = rv.tenant_id "
                    "LEFT JOIN master_resumes s "
                    "ON s.resume_id = rv.source_resume_id "
                    "AND s.tenant_id = rv.tenant_id "
                    "WHERE rv.tenant_id = ?",
                    (tenant_id,),
                ).fetchall()
                variants = {
                    variant_row["resume_id"]: self._variant_projection(
                        variant_row
                    )
                    for variant_row in variant_rows
                }
                active_sources = {
                    variant_row["source_resume_id"]
                    for variant_row in variant_rows
                    if variant_row["source_resume_id"]
                    and variant_row["archived_at"] is None
                }
                result = []
                for row in rows:
                    variant = variants.get(row["resume_id"])
                    if variant is not None and (
                        variant.get("archived") or not include_variants
                    ):
                        continue
                    version_row = conn.execute(
                        "SELECT content FROM resume_versions "
                        "WHERE resume_id = ? AND tenant_id = ? AND version = ?",
                        (
                            row["resume_id"],
                            tenant_id,
                            row["current_version"],
                        ),
                    ).fetchone()
                    result.append(
                        {
                            "resume_id": row["resume_id"],
                            "title": row["title"],
                            "kind": "variant" if variant else "master",
                            "variant": variant,
                            "unclassified": (
                                variant is None
                                and row["resume_id"] not in active_sources
                            ),
                            "current_version": row["current_version"],
                            "content": (
                                version_row["content"] if version_row else ""
                            ),
                            "created_at": row["created_at"],
                            "updated_at": row["updated_at"],
                            "latest_diagnosis_job_id": row[
                                "latest_diagnosis_job_id"
                            ],
                            "latest_diagnosis": self._latest_diagnosis_for_row(
                                row,
                                version_row["content"] if version_row else "",
                            ),
                            # 列表投影补齐（B7 遗留）：get_master_resume 一直
                            # 返回 diagnosis_status，列表漏了——前端 ATS 徽标
                            # 只能靠 latest_diagnosis 兜底推断。
                            "diagnosis_status": self._diagnosis_for_row(
                                row,
                                version_row["content"] if version_row else "",
                            ),
                        }
                    )
                return result

    def update_master_resume(
        self, tenant_id: str, resume_id: str, content: str
    ) -> Optional[dict[str, Any]]:
        if not content.strip():
            raise UserStoreError("Resume content cannot be empty")
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                variant = conn.execute(
                    "SELECT 1 FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                if variant is not None:
                    raise ResumeLibraryError(
                        "variant_content_read_only",
                        "方向版本正文由来源主简历同步生成，不可直接编辑",
                        status_code=409,
                    )
                row = conn.execute(
                    "SELECT current_version FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                if row is None:
                    return None
                max_row = conn.execute(
                    "SELECT MAX(version) AS max_version FROM resume_versions "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                next_version = (max_row["max_version"] or 0) + 1
                version_id = uuid.uuid4().hex
                now = self._clock()
                conn.execute(
                    "INSERT INTO resume_versions ("
                    "version_id, resume_id, tenant_id, version, content, "
                    "created_at"
                    ") VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        version_id,
                        resume_id,
                        tenant_id,
                        next_version,
                        content,
                        now,
                    ),
                )
                conn.execute(
                    "UPDATE master_resumes SET current_version = ?, "
                    "updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (next_version, now, resume_id, tenant_id),
                )
                # Any canonical source version bump invalidates dependent
                # variants; sync paths re-evaluate right after this.
                conn.execute(
                    "UPDATE resume_variants SET sync_state = 'stale', "
                    "sync_error = ?, updated_at = ? "
                    "WHERE tenant_id = ? AND source_resume_id = ? "
                    "AND archived_at IS NULL AND sync_state = 'current'",
                    (
                        "来源主简历已有新版本，等待同步",
                        now,
                        tenant_id,
                        resume_id,
                    ),
                )
        return self.get_master_resume(tenant_id, resume_id)

    def rollback_master_resume(
        self, tenant_id: str, resume_id: str, version: int
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                variant = conn.execute(
                    "SELECT 1 FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                if variant is not None:
                    raise ResumeLibraryError(
                        "variant_content_read_only",
                        "方向版本正文由来源主简历同步生成，不可直接回滚",
                        status_code=409,
                    )
                exists = conn.execute(
                    "SELECT 1 FROM resume_versions "
                    "WHERE resume_id = ? AND tenant_id = ? AND version = ?",
                    (resume_id, tenant_id, version),
                ).fetchone()
                if exists is None:
                    return None
                now = self._clock()
                conn.execute(
                    "UPDATE master_resumes SET current_version = ?, "
                    "updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (version, now, resume_id, tenant_id),
                )
                conn.execute(
                    "UPDATE resume_variants SET sync_state = 'stale', "
                    "sync_error = ?, updated_at = ? "
                    "WHERE tenant_id = ? AND source_resume_id = ? "
                    "AND archived_at IS NULL AND sync_state = 'current'",
                    (
                        "来源主简历已回滚，等待同步",
                        now,
                        tenant_id,
                        resume_id,
                    ),
                )
        return self.get_master_resume(tenant_id, resume_id)

    def set_latest_diagnosis_job(
        self, tenant_id: str, resume_id: str, job_id: str
    ) -> Optional[dict[str, Any]]:
        """Remember the newest diagnosis job for a master resume."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE master_resumes SET latest_diagnosis_job_id = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (job_id, resume_id, tenant_id),
                )
                if cursor.rowcount == 0:
                    return None
        return self.get_master_resume(tenant_id, resume_id)

    def clear_latest_diagnosis_job(
        self, tenant_id: str, resume_id: str
    ) -> Optional[dict[str, Any]]:
        """Drop a diagnosis job reference whose analysis job no longer exists."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE master_resumes SET latest_diagnosis_job_id = NULL "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                )
                if cursor.rowcount == 0:
                    return None
        return self.get_master_resume(tenant_id, resume_id)

    def set_latest_diagnosis_snapshot(
        self,
        tenant_id: str,
        resume_id: str,
        diagnosis: dict[str, Any],
        source_hash: str,
    ) -> Optional[dict[str, Any]]:
        """Persist the latest successful diagnosis for a master resume."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE master_resumes SET latest_diagnosis_json = ?, "
                    "latest_diagnosis_source_hash = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (
                        json.dumps(
                            diagnosis, ensure_ascii=False, separators=(",", ":")
                        ),
                        source_hash,
                        resume_id,
                        tenant_id,
                    ),
                )
                if cursor.rowcount == 0:
                    return None
        return self.get_master_resume(tenant_id, resume_id)

    def get_latest_diagnosis_snapshot(
        self, tenant_id: str, resume_id: str
    ) -> Optional[tuple[dict[str, Any], str]]:
        """Return (diagnosis, source_hash) when a snapshot exists."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT latest_diagnosis_json, "
                    "latest_diagnosis_source_hash FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                ).fetchone()
                if row is None or not row["latest_diagnosis_json"]:
                    return None
                try:
                    diagnosis = json.loads(row["latest_diagnosis_json"])
                except json.JSONDecodeError:
                    return None
                return diagnosis, row["latest_diagnosis_source_hash"] or ""

    def list_resume_diagnosis_refs(self) -> list[dict[str, Any]]:
        """Return every resume row for the startup snapshot backfill."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT r.resume_id, r.tenant_id, r.current_version, "
                    "r.latest_diagnosis_job_id, r.latest_diagnosis_json, "
                    "v.content FROM master_resumes r "
                    "JOIN resume_versions v ON v.resume_id = r.resume_id "
                    "AND v.version = r.current_version "
                    "WHERE r.latest_diagnosis_job_id IS NOT NULL"
                ).fetchall()
                return [
                    {
                        "resume_id": row["resume_id"],
                        "tenant_id": row["tenant_id"],
                        "latest_diagnosis_job_id": row[
                            "latest_diagnosis_job_id"
                        ],
                        "has_snapshot": bool(row["latest_diagnosis_json"]),
                        "content": row["content"] or "",
                    }
                    for row in rows
                ]

    def _profile_for_row(
        self, row: sqlite3.Row, content: str
    ) -> Optional[dict[str, Any]]:
        """Return the stored structured profile plus a staleness flag.

        ``stale`` 为 True 表示简历内容在抽取后发生过变化——网申回填消费前
        应提示重抽（与 diagnosis 的 source_hash 机制同款）。
        """
        import hashlib as _hashlib
        import json as _json

        if not row["profile_json"]:
            return None
        try:
            profile = _json.loads(row["profile_json"])
        except (TypeError, ValueError):
            return None
        sha = _hashlib.sha256((content or "").encode("utf-8")).hexdigest()
        return {
            "data": profile,
            "model": row["profile_model"],
            "stale": row["profile_source_sha256"] != sha,
        }

    def save_resume_profile(
        self,
        tenant_id: str,
        resume_id: str,
        profile: dict[str, Any],
        source_sha256: str,
        model: str,
    ) -> Optional[dict[str, Any]]:
        """Persist the structured profile for one master resume."""
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE master_resumes SET profile_json = ?, "
                    "profile_source_sha256 = ?, profile_model = ?, "
                    "updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (
                        json.dumps(profile, ensure_ascii=False),
                        source_sha256,
                        model,
                        time.time(),
                        resume_id,
                        tenant_id,
                    ),
                )
                if cursor.rowcount == 0:
                    return None
        return self.get_master_resume(tenant_id, resume_id)

    def _latest_diagnosis_for_row(
        self,
        row: sqlite3.Row,
        content: str,
    ) -> Optional[dict[str, Any]]:
        """Return the persisted diagnosis only when content still matches."""
        raw = row["latest_diagnosis_json"] if "latest_diagnosis_json" in row.keys() else None
        source_hash = (
            row["latest_diagnosis_source_hash"]
            if "latest_diagnosis_source_hash" in row.keys()
            else None
        )
        if not raw or not source_hash:
            return None
        if source_hash != hashlib.sha256((content or "").encode("utf-8")).hexdigest():
            return None
        try:
            diagnosis = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return diagnosis if isinstance(diagnosis, dict) else None

    def _diagnosis_for_row(
        self,
        row: sqlite3.Row,
        content: str,
        *,
        expected_model: str | None = None,
        expected_prompt_version: str | None = None,
    ) -> dict[str, Any]:
        """Return the persisted diagnosis with staleness info (module 4).

        Three states:
        - ``valid``: content hash + prompt version match, diagnosis is usable.
        - ``stale``: diagnosis exists but content or prompt version changed.
        - ``missing``: no diagnosis has been run yet.

        The dual-key check (content hash + DIAG_PROMPT_VERSION) mirrors the
        profile staleness mechanism (``_profile_for_row``).
        """
        raw = (
            row["latest_diagnosis_json"]
            if "latest_diagnosis_json" in row.keys()
            else None
        )
        source_hash = (
            row["latest_diagnosis_source_hash"]
            if "latest_diagnosis_source_hash" in row.keys()
            else None
        )
        if not raw or not source_hash:
            return {"status": "missing", "data": None, "model": None, "reason": None}
        try:
            diagnosis = json.loads(raw)
        except json.JSONDecodeError:
            return {"status": "missing", "data": None, "model": None, "reason": None}
        if not isinstance(diagnosis, dict):
            return {"status": "missing", "data": None, "model": None, "reason": None}
        sha = hashlib.sha256((content or "").encode("utf-8")).hexdigest()
        if source_hash != sha:
            return {
                "status": "stale",
                "data": diagnosis,
                "model": diagnosis.get("model"),
                "reason": "简历内容已变更，诊断已过期",
            }
        if expected_prompt_version is not None:
            diag_version = diagnosis.get("prompt_version") or ""
            if diag_version and diag_version != expected_prompt_version:
                return {
                    "status": "stale",
                    "data": diagnosis,
                    "model": diagnosis.get("model"),
                    "reason": "诊断提示词已更新，请重新诊断",
                }
        if expected_model is not None and diagnosis.get("model") != expected_model:
            return {
                "status": "stale",
                "data": diagnosis,
                "model": diagnosis.get("model"),
                "reason": "模型已切换，请重新诊断",
            }
        return {"status": "valid", "data": diagnosis, "model": diagnosis.get("model"), "reason": None}

    @staticmethod
    def _direction_name_key(name: str) -> str:
        return unicodedata.normalize("NFKC", name).strip().casefold()

    @staticmethod
    def _direction_projection(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "direction_id": row["direction_id"],
            "name": row["name"],
            "description": row["description"],
            "sort_order": row["sort_order"],
            "archived": row["archived_at"] is not None,
            "archived_at": row["archived_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _variant_projection(row: sqlite3.Row) -> dict[str, Any]:
        def json_list(column: str) -> list[Any]:
            try:
                value = json.loads(row[column] or "[]")
            except (TypeError, ValueError):
                return []
            return value if isinstance(value, list) else []

        def json_object(column: str) -> dict[str, Any]:
            try:
                value = json.loads(row[column] or "{}")
            except (TypeError, ValueError):
                return {}
            return value if isinstance(value, dict) else {}

        source_id = row["source_resume_id"]
        source_present = bool(source_id and row["source_title"] is not None)
        source = (
            {
                "resume_id": source_id,
                "title": row["source_title"],
                "current_version": row["source_current_version"],
            }
            if source_present
            else None
        )
        sync_state = row["sync_state"]
        sync_error = row["sync_error"]
        if source_id and not source_present:
            sync_state = "source_missing"
            sync_error = "来源主简历已不存在"
        raw_presets = json_object("strategy_presets_json")
        strategy_presets = {
            key: (
                raw_presets[key]
                if isinstance(raw_presets.get(key), bool)
                else True
            )
            for key in STRATEGY_PRESET_KEYS
        }
        return {
            "variant_id": row["resume_id"],
            "resume_id": row["resume_id"],
            "name": row["variant_name"],
            "direction_id": row["direction_id"],
            "direction": {
                "direction_id": row["direction_id"],
                "name": row["direction_name"],
            },
            "source_resume_id": source_id if source_present else None,
            "source": source,
            "selected_projects": json_list("selected_projects_json"),
            "project_rules": json_list("project_rules_json"),
            "strategy_presets": strategy_presets,
            "sync_mode": row["sync_mode"],
            "source_version": row["source_version"],
            "source_sha256": row["source_sha256"],
            "last_synced_at": row["last_synced_at"],
            "sync_state": sync_state,
            "sync_error": sync_error,
            "current_version": row["variant_current_version"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "archived": row["archived_at"] is not None,
            "archived_at": row["archived_at"],
        }

    @staticmethod
    def _validate_direction_name(name: str) -> tuple[str, str]:
        cleaned = (name or "").strip()
        if not cleaned:
            raise UserStoreError("Direction name is required")
        if len(cleaned) > 80:
            raise UserStoreError("Direction name is too long")
        return cleaned, MasterResumeStore._direction_name_key(cleaned)

    @staticmethod
    def _assert_direction_name_available(
        conn: sqlite3.Connection,
        tenant_id: str,
        name: str,
        *,
        exclude_id: str | None = None,
    ) -> None:
        target = MasterResumeStore._direction_name_key(name)
        rows = conn.execute(
            "SELECT direction_id, name FROM resume_directions "
            "WHERE tenant_id = ? AND archived_at IS NULL",
            (tenant_id,),
        ).fetchall()
        for row in rows:
            if row["direction_id"] == exclude_id:
                continue
            if MasterResumeStore._direction_name_key(row["name"]) == target:
                raise ResumeLibraryError(
                    "direction_name_conflict",
                    "A direction with this name already exists",
                )

    def list_resume_directions(
        self, tenant_id: str, *, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                where = "tenant_id = ?"
                params: list[Any] = [tenant_id]
                if not include_archived:
                    where += " AND archived_at IS NULL"
                rows = conn.execute(
                    "SELECT * FROM resume_directions "
                    f"WHERE {where} ORDER BY sort_order ASC, created_at ASC",
                    params,
                ).fetchall()
                return [self._direction_projection(row) for row in rows]

    def get_resume_direction(
        self, tenant_id: str, direction_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT * FROM resume_directions "
                    "WHERE direction_id = ? AND tenant_id = ?",
                    (direction_id, tenant_id),
                ).fetchone()
                return self._direction_projection(row) if row else None

    def create_resume_direction(
        self, tenant_id: str, name: str, description: str = ""
    ) -> dict[str, Any]:
        cleaned, _ = self._validate_direction_name(name)
        description = (description or "").strip()
        if len(description) > 500:
            raise UserStoreError("Direction description is too long")
        direction_id = uuid.uuid4().hex
        now = self._clock()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                self._assert_direction_name_available(conn, tenant_id, cleaned)
                row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), -1) AS current_max "
                    "FROM resume_directions WHERE tenant_id = ?",
                    (tenant_id,),
                ).fetchone()
                sort_order = int(row["current_max"]) + 1
                conn.execute(
                    "INSERT INTO resume_directions ("
                    "direction_id, tenant_id, name, description, sort_order, "
                    "archived_at, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, NULL, ?, ?)",
                    (
                        direction_id,
                        tenant_id,
                        cleaned,
                        description,
                        sort_order,
                        now,
                        now,
                    ),
                )
        created = self.get_resume_direction(tenant_id, direction_id)
        assert created is not None
        return created

    def update_resume_direction(
        self,
        tenant_id: str,
        direction_id: str,
        changes: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT * FROM resume_directions "
                    "WHERE direction_id = ? AND tenant_id = ?",
                    (direction_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                name = current["name"]
                description = current["description"]
                archived_at = current["archived_at"]
                sort_order = current["sort_order"]
                if changes.get("name") is not None:
                    name, _ = self._validate_direction_name(
                        changes["name"]
                    )
                    self._assert_direction_name_available(
                        conn,
                        tenant_id,
                        name,
                        exclude_id=direction_id,
                    )
                if changes.get("description") is not None:
                    description = str(changes["description"]).strip()
                    if len(description) > 500:
                        raise UserStoreError(
                            "Direction description is too long"
                        )
                if changes.get("archived") is True:
                    if archived_at is None:
                        archived_at = self._clock()
                elif changes.get("archived") is False:
                    if archived_at is not None:
                        self._assert_direction_name_available(
                            conn,
                            tenant_id,
                            name,
                            exclude_id=direction_id,
                        )
                        max_row = conn.execute(
                            "SELECT COALESCE(MAX(sort_order), -1) "
                            "AS current_max FROM resume_directions "
                            "WHERE tenant_id = ? AND archived_at IS NULL",
                            (tenant_id,),
                        ).fetchone()
                        sort_order = int(max_row["current_max"]) + 1
                    archived_at = None
                conn.execute(
                    "UPDATE resume_directions SET name = ?, description = ?, "
                    "sort_order = ?, archived_at = ?, updated_at = ? "
                    "WHERE direction_id = ? AND tenant_id = ?",
                    (
                        name,
                        description,
                        sort_order,
                        archived_at,
                        self._clock(),
                        direction_id,
                        tenant_id,
                    ),
                )
        return self.get_resume_direction(tenant_id, direction_id)

    def reorder_resume_directions(
        self, tenant_id: str, direction_ids: list[str]
    ) -> list[dict[str, Any]]:
        requested = [str(item) for item in direction_ids]
        if len(requested) != len(set(requested)):
            raise ResumeLibraryError(
                "invalid_direction_order",
                "Direction order contains duplicates",
                status_code=422,
            )
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                active_rows = conn.execute(
                    "SELECT direction_id FROM resume_directions "
                    "WHERE tenant_id = ? AND archived_at IS NULL",
                    (tenant_id,),
                ).fetchall()
                active_ids = {row["direction_id"] for row in active_rows}
                if set(requested) != active_ids:
                    raise ResumeLibraryError(
                        "invalid_direction_order",
                        "Direction order must include every active direction once",
                        status_code=422,
                    )
                now = self._clock()
                for index, direction_id in enumerate(requested):
                    conn.execute(
                        "UPDATE resume_directions SET sort_order = ?, "
                        "updated_at = ? "
                        "WHERE direction_id = ? AND tenant_id = ?",
                        (index, now, direction_id, tenant_id),
                    )
        return self.list_resume_directions(tenant_id)

    def list_resume_variants(
        self, tenant_id: str, *, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                where = "rv.tenant_id = ?"
                if not include_archived:
                    where += " AND rv.archived_at IS NULL"
                rows = conn.execute(
                    "SELECT rv.*, d.name AS direction_name, "
                    "r.title AS variant_name, "
                    "r.current_version AS variant_current_version, "
                    "s.title AS source_title, "
                    "s.current_version AS source_current_version "
                    "FROM resume_variants rv "
                    "JOIN master_resumes r "
                    "ON r.resume_id = rv.resume_id "
                    "AND r.tenant_id = rv.tenant_id "
                    "LEFT JOIN resume_directions d "
                    "ON d.direction_id = rv.direction_id "
                    "AND d.tenant_id = rv.tenant_id "
                    "LEFT JOIN master_resumes s "
                    "ON s.resume_id = rv.source_resume_id "
                    "AND s.tenant_id = rv.tenant_id "
                    f"WHERE {where} ORDER BY d.sort_order ASC, rv.updated_at DESC",
                    (tenant_id,),
                ).fetchall()
                return [self._variant_projection(row) for row in rows]

    def get_resume_variant(
        self, tenant_id: str, variant_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT rv.*, d.name AS direction_name, "
                    "r.title AS variant_name, "
                    "r.current_version AS variant_current_version, "
                    "s.title AS source_title, "
                    "s.current_version AS source_current_version "
                    "FROM resume_variants rv "
                    "JOIN master_resumes r "
                    "ON r.resume_id = rv.resume_id "
                    "AND r.tenant_id = rv.tenant_id "
                    "LEFT JOIN resume_directions d "
                    "ON d.direction_id = rv.direction_id "
                    "AND d.tenant_id = rv.tenant_id "
                    "LEFT JOIN master_resumes s "
                    "ON s.resume_id = rv.source_resume_id "
                    "AND s.tenant_id = rv.tenant_id "
                    "WHERE rv.resume_id = ? AND rv.tenant_id = ?",
                    (variant_id, tenant_id),
                ).fetchone()
                return self._variant_projection(row) if row else None

    def create_resume_variant(
        self,
        tenant_id: str,
        *,
        direction_id: str,
        source_resume_id: str,
        title: str,
        content: str,
        selected_projects: list[Any],
        project_rules: list[Any],
        strategy_presets: dict[str, Any] | None = None,
        sync_mode: str,
        source_version: int,
        source_sha256: str,
        sync_state: str = "current",
        sync_error: str | None = None,
    ) -> dict[str, Any]:
        if sync_mode not in ("auto", "manual", "paused"):
            raise ResumeLibraryError(
                "invalid_sync_mode", "Unknown sync mode", status_code=422
            )
        if not content.strip():
            raise UserStoreError("Variant content cannot be empty")
        variant_id = uuid.uuid4().hex
        version_id = uuid.uuid4().hex
        now = self._clock()
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                direction = conn.execute(
                    "SELECT * FROM resume_directions "
                    "WHERE direction_id = ? AND tenant_id = ?",
                    (direction_id, tenant_id),
                ).fetchone()
                if direction is None or direction["archived_at"] is not None:
                    raise ResumeLibraryError(
                        "direction_not_found",
                        "Direction not found",
                        status_code=404,
                    )
                source = conn.execute(
                    "SELECT 1 FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (source_resume_id, tenant_id),
                ).fetchone()
                if source is None:
                    raise ResumeLibraryError(
                        "source_resume_not_found",
                        "Source master resume not found",
                        status_code=404,
                    )
                source_variant = conn.execute(
                    "SELECT 1 FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (source_resume_id, tenant_id),
                ).fetchone()
                if source_variant is not None:
                    raise ResumeLibraryError(
                        "source_resume_required",
                        "A variant must use a canonical master resume",
                        status_code=422,
                    )
                active = conn.execute(
                    "SELECT 1 FROM resume_variants "
                    "WHERE tenant_id = ? AND direction_id = ? "
                    "AND archived_at IS NULL",
                    (tenant_id, direction_id),
                ).fetchone()
                if active is not None:
                    raise ResumeLibraryError(
                        "direction_has_active_variant",
                        "This direction already has an active variant",
                    )
                conn.execute(
                    "INSERT INTO master_resumes ("
                    "resume_id, tenant_id, title, current_version, "
                    "created_at, updated_at"
                    ") VALUES (?, ?, ?, 1, ?, ?)",
                    (variant_id, tenant_id, title, now, now),
                )
                conn.execute(
                    "INSERT INTO resume_versions ("
                    "version_id, resume_id, tenant_id, version, content, "
                    "created_at"
                    ") VALUES (?, ?, ?, 1, ?, ?)",
                    (version_id, variant_id, tenant_id, content, now),
                )
                conn.execute(
                    "INSERT INTO resume_variants ("
                    "resume_id, tenant_id, direction_id, source_resume_id, "
                    "selected_projects_json, project_rules_json, "
                    "strategy_presets_json, sync_mode, source_version, "
                    "source_sha256, last_synced_at, sync_state, sync_error, "
                    "created_at, updated_at, archived_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "NULL)",
                    (
                        variant_id,
                        tenant_id,
                        direction_id,
                        source_resume_id,
                        json.dumps(selected_projects, ensure_ascii=False),
                        json.dumps(project_rules, ensure_ascii=False),
                        json.dumps(
                            strategy_presets or {}, ensure_ascii=False
                        ),
                        sync_mode,
                        source_version,
                        source_sha256,
                        now,
                        sync_state,
                        sync_error,
                        now,
                        now,
                    ),
                )
        created = self.get_resume_variant(tenant_id, variant_id)
        assert created is not None
        return created

    def update_resume_variant_config(
        self,
        tenant_id: str,
        variant_id: str,
        changes: dict[str, Any],
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT * FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (variant_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                if current["archived_at"] is not None:
                    raise ResumeLibraryError(
                        "variant_archived", "Variant is archived"
                    )
                name = changes.get("name")
                direction_id = changes.get("direction_id")
                if direction_id is not None and direction_id != current["direction_id"]:
                    direction = conn.execute(
                        "SELECT * FROM resume_directions "
                        "WHERE direction_id = ? AND tenant_id = ?",
                        (direction_id, tenant_id),
                    ).fetchone()
                    if direction is None or direction["archived_at"] is not None:
                        raise ResumeLibraryError(
                            "direction_not_found",
                            "Direction not found",
                            status_code=404,
                        )
                    conflict = conn.execute(
                        "SELECT 1 FROM resume_variants "
                        "WHERE tenant_id = ? AND direction_id = ? "
                        "AND archived_at IS NULL AND resume_id != ?",
                        (tenant_id, direction_id, variant_id),
                    ).fetchone()
                    if conflict is not None:
                        raise ResumeLibraryError(
                            "direction_has_active_variant",
                            "This direction already has an active variant",
                        )
                sync_mode = changes.get("sync_mode")
                if sync_mode is not None and sync_mode not in (
                    "auto",
                    "manual",
                    "paused",
                ):
                    raise ResumeLibraryError(
                        "invalid_sync_mode",
                        "Unknown sync mode",
                        status_code=422,
                    )
                sets: list[str] = []
                values: list[Any] = []
                renamed = name is not None
                if name is not None:
                    cleaned_name = str(name).strip()
                    if not cleaned_name:
                        raise UserStoreError("Variant name is required")
                    conn.execute(
                        "UPDATE master_resumes SET title = ?, updated_at = ? "
                        "WHERE resume_id = ? AND tenant_id = ?",
                        (cleaned_name[:200], self._clock(), variant_id, tenant_id),
                    )
                if direction_id is not None:
                    sets.append("direction_id = ?")
                    values.append(direction_id)
                if changes.get("selected_projects") is not None:
                    sets.append("selected_projects_json = ?")
                    values.append(
                        json.dumps(
                            changes["selected_projects"], ensure_ascii=False
                        )
                    )
                if changes.get("project_rules") is not None:
                    sets.append("project_rules_json = ?")
                    values.append(
                        json.dumps(changes["project_rules"], ensure_ascii=False)
                    )
                if changes.get("strategy_presets") is not None:
                    sets.append("strategy_presets_json = ?")
                    values.append(
                        json.dumps(
                            changes["strategy_presets"], ensure_ascii=False
                        )
                    )
                if sync_mode is not None:
                    sets.append("sync_mode = ?")
                    values.append(sync_mode)
                if sets or renamed:
                    sets.append("updated_at = ?")
                    values.append(self._clock())
                    values.extend([variant_id, tenant_id])
                    conn.execute(
                        f"UPDATE resume_variants SET {', '.join(sets)} "
                        "WHERE resume_id = ? AND tenant_id = ?",
                        values,
                    )
        return self.get_resume_variant(tenant_id, variant_id)

    def detach_resume_variant(
        self, tenant_id: str, variant_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT archived_at FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (variant_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                if current["archived_at"] is not None:
                    raise ResumeLibraryError(
                        "variant_archived", "Variant is archived"
                    )
                conn.execute(
                    "UPDATE resume_variants SET source_resume_id = NULL, "
                    "source_version = NULL, source_sha256 = NULL, "
                    "sync_state = 'source_missing', "
                    "sync_error = ?, updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (
                        "已解除来源绑定；已保留最后同步内容与历史",
                        self._clock(),
                        variant_id,
                        tenant_id,
                    ),
                )
        return self.get_resume_variant(tenant_id, variant_id)

    def rebind_resume_variant(
        self,
        tenant_id: str,
        variant_id: str,
        source_resume_id: str,
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                variant = conn.execute(
                    "SELECT archived_at FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (variant_id, tenant_id),
                ).fetchone()
                if variant is None:
                    return None
                if variant["archived_at"] is not None:
                    raise ResumeLibraryError(
                        "variant_archived", "Variant is archived"
                    )
                source = conn.execute(
                    "SELECT 1 FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (source_resume_id, tenant_id),
                ).fetchone()
                if source is None:
                    raise ResumeLibraryError(
                        "source_resume_not_found",
                        "Source master resume not found",
                        status_code=404,
                    )
                source_variant = conn.execute(
                    "SELECT 1 FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (source_resume_id, tenant_id),
                ).fetchone()
                if source_variant is not None:
                    raise ResumeLibraryError(
                        "source_resume_required",
                        "A variant must use a canonical master resume",
                        status_code=422,
                    )
                conn.execute(
                    "UPDATE resume_variants SET source_resume_id = ?, "
                    "source_version = NULL, source_sha256 = NULL, "
                    "sync_state = 'needs_review', sync_error = ?, "
                    "updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (
                        source_resume_id,
                        "来源已更换，等待重新同步确认",
                        self._clock(),
                        variant_id,
                        tenant_id,
                    ),
                )
        return self.get_resume_variant(tenant_id, variant_id)

    def archive_resume_variant(
        self, tenant_id: str, variant_id: str
    ) -> bool:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE resume_variants SET archived_at = ?, "
                    "updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ? "
                    "AND archived_at IS NULL",
                    (
                        self._clock(),
                        self._clock(),
                        variant_id,
                        tenant_id,
                    ),
                )
                return cursor.rowcount > 0

    def list_variant_ids_for_source(
        self,
        tenant_id: str,
        source_resume_id: str,
        *,
        include_archived: bool = False,
    ) -> list[str]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                where = "tenant_id = ? AND source_resume_id = ?"
                if not include_archived:
                    where += " AND archived_at IS NULL"
                rows = conn.execute(
                    "SELECT resume_id FROM resume_variants "
                    f"WHERE {where} ORDER BY created_at ASC",
                    (tenant_id, source_resume_id),
                ).fetchall()
                return [row["resume_id"] for row in rows]

    def set_variant_sync_state(
        self,
        tenant_id: str,
        variant_id: str,
        state: str,
        error: str | None = None,
    ) -> Optional[dict[str, Any]]:
        if state not in (
            "current",
            "stale",
            "needs_review",
            "source_missing",
            "error",
        ):
            raise ValueError(f"Invalid variant sync state: {state}")
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "UPDATE resume_variants SET sync_state = ?, "
                    "sync_error = ?, updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (state, error, self._clock(), variant_id, tenant_id),
                )
                if cursor.rowcount == 0:
                    return None
        return self.get_resume_variant(tenant_id, variant_id)

    def apply_variant_sync(
        self,
        tenant_id: str,
        variant_id: str,
        *,
        source_version: int,
        source_sha256: str,
        content: str,
        state: str = "current",
        error: str | None = None,
    ) -> Optional[dict[str, Any]]:
        if not content.strip():
            raise UserStoreError("Variant content cannot be empty")
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                variant = conn.execute(
                    "SELECT * FROM resume_variants "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (variant_id, tenant_id),
                ).fetchone()
                if variant is None:
                    return None
                if variant["archived_at"] is not None:
                    raise ResumeLibraryError(
                        "variant_archived", "Variant is archived"
                    )
                master = conn.execute(
                    "SELECT current_version FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (variant_id, tenant_id),
                ).fetchone()
                current_content = ""
                if master is not None:
                    current = conn.execute(
                        "SELECT content FROM resume_versions "
                        "WHERE resume_id = ? AND tenant_id = ? AND version = ?",
                        (variant_id, tenant_id, master["current_version"]),
                    ).fetchone()
                    current_content = current["content"] if current else ""
                now = self._clock()
                if content != current_content:
                    max_row = conn.execute(
                        "SELECT COALESCE(MAX(version), 0) AS max_version "
                        "FROM resume_versions "
                        "WHERE resume_id = ? AND tenant_id = ?",
                        (variant_id, tenant_id),
                    ).fetchone()
                    next_version = int(max_row["max_version"]) + 1
                    conn.execute(
                        "INSERT INTO resume_versions ("
                        "version_id, resume_id, tenant_id, version, content, "
                        "created_at"
                        ") VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            uuid.uuid4().hex,
                            variant_id,
                            tenant_id,
                            next_version,
                            content,
                            now,
                        ),
                    )
                    conn.execute(
                        "UPDATE master_resumes SET current_version = ?, "
                        "updated_at = ? "
                        "WHERE resume_id = ? AND tenant_id = ?",
                        (next_version, now, variant_id, tenant_id),
                    )
                conn.execute(
                    "UPDATE resume_variants SET source_version = ?, "
                    "source_sha256 = ?, last_synced_at = ?, "
                    "sync_state = ?, sync_error = ?, updated_at = ? "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (
                        source_version,
                        source_sha256,
                        now,
                        state,
                        error,
                        now,
                        variant_id,
                        tenant_id,
                    ),
                )
        return self.get_resume_variant(tenant_id, variant_id)

    def get_master_resume_version(
        self, tenant_id: str, resume_id: str, version: int
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT version, content, created_at FROM resume_versions "
                    "WHERE resume_id = ? AND tenant_id = ? AND version = ?",
                    (resume_id, tenant_id, version),
                ).fetchone()
                if row is None:
                    return None
                return {
                    "resume_id": resume_id,
                    "version": row["version"],
                    "content": row["content"],
                    "created_at": row["created_at"],
                }

    def delete_master_resume(
        self, tenant_id: str, resume_id: str
    ) -> bool:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                cursor = conn.execute(
                    "DELETE FROM resume_versions "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                )
                deleted = conn.execute(
                    "DELETE FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (resume_id, tenant_id),
                )
                return deleted.rowcount > 0 or cursor.rowcount > 0

    def _clock(self) -> float:
        return time.time()

    def _ensure_initialized(self) -> None:
        super()._ensure_initialized(_MASTER_RESUME_SCHEMA)


class ApplicationStore(_SqliteStore):
    """Dormant per-tenant application records with pinned resume snapshots.

    ADR-0027: the job library is the single source for delivery-loop state.
    This store and its routes are retained only for legacy data compatibility
    until a dedicated cleanup ticket removes them.
    """

    def __init__(
        self,
        db_path: str | Path | None = None,
        clock: callable = time.time,
    ) -> None:
        super().__init__(db_path)
        self._clock = clock

    def create_application(
        self,
        tenant_id: str,
        title: str,
        master_resume_id: str,
        jd_text: str | None = None,
        jd_url: str | None = None,
    ) -> dict[str, Any]:
        title = title.strip()
        if not title:
            raise UserStoreError("An application title is required")
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                resume = conn.execute(
                    "SELECT current_version FROM master_resumes "
                    "WHERE resume_id = ? AND tenant_id = ?",
                    (master_resume_id, tenant_id),
                ).fetchone()
                if resume is None:
                    raise UserStoreError("Master resume not found")
                version_row = conn.execute(
                    "SELECT content FROM resume_versions "
                    "WHERE resume_id = ? AND tenant_id = ? AND version = ?",
                    (master_resume_id, tenant_id, resume["current_version"]),
                ).fetchone()
                snapshot = version_row["content"] if version_row else ""
                application_id = uuid.uuid4().hex
                now = self._clock()
                conn.execute(
                    "INSERT INTO applications ("
                    "application_id, tenant_id, title, master_resume_id, "
                    "resume_version, resume_snapshot, jd_text, jd_url, status, "
                    "latest_job_id, created_at, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'draft', NULL, ?, ?)",
                    (
                        application_id,
                        tenant_id,
                        title,
                        master_resume_id,
                        resume["current_version"],
                        snapshot,
                        jd_text,
                        jd_url,
                        now,
                        now,
                    ),
                )
        return self.get_application(tenant_id, application_id)

    def get_application(
        self, tenant_id: str, application_id: str
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                row = conn.execute(
                    "SELECT application_id, tenant_id, title, "
                    "master_resume_id, resume_version, resume_snapshot, "
                    "jd_text, jd_url, status, latest_job_id, created_at, "
                    "updated_at FROM applications "
                    "WHERE application_id = ? AND tenant_id = ?",
                    (application_id, tenant_id),
                ).fetchone()
                if row is None:
                    return None
                return self._row_to_application(row)

    def list_applications(self, tenant_id: str) -> list[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                rows = conn.execute(
                    "SELECT application_id, tenant_id, title, "
                    "master_resume_id, resume_version, resume_snapshot, "
                    "jd_text, jd_url, status, latest_job_id, created_at, "
                    "updated_at FROM applications "
                    "WHERE tenant_id = ? ORDER BY updated_at DESC",
                    (tenant_id,),
                ).fetchall()
                return [self._row_to_application(row) for row in rows]

    def update_application(
        self,
        tenant_id: str,
        application_id: str,
        title: str | None = None,
        jd_text: str | None = None,
        jd_url: str | None = None,
        status: str | None = None,
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT 1 FROM applications "
                    "WHERE application_id = ? AND tenant_id = ?",
                    (application_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                sets = ["updated_at = ?"]
                values: list[Any] = [self._clock()]
                if title is not None:
                    if not title.strip():
                        raise UserStoreError("An application title is required")
                    sets.append("title = ?")
                    values.append(title.strip())
                if jd_text is not None:
                    sets.append("jd_text = ?")
                    values.append(jd_text)
                if jd_url is not None:
                    sets.append("jd_url = ?")
                    values.append(jd_url)
                if status is not None:
                    if not str(status).strip():
                        raise UserStoreError(
                            "An application status is required"
                        )
                    sets.append("status = ?")
                    values.append(str(status).strip())
                values.extend([application_id, tenant_id])
                conn.execute(
                    f"UPDATE applications SET {', '.join(sets)} "
                    "WHERE application_id = ? AND tenant_id = ?",
                    values,
                )
        return self.get_application(tenant_id, application_id)

    def set_application_job(
        self,
        tenant_id: str,
        application_id: str,
        job_id: str,
        status: str,
    ) -> Optional[dict[str, Any]]:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                current = conn.execute(
                    "SELECT 1 FROM applications "
                    "WHERE application_id = ? AND tenant_id = ?",
                    (application_id, tenant_id),
                ).fetchone()
                if current is None:
                    return None
                conn.execute(
                    "UPDATE applications SET latest_job_id = ?, status = ?, "
                    "updated_at = ? "
                    "WHERE application_id = ? AND tenant_id = ?",
                    (job_id, status, self._clock(), application_id, tenant_id),
                )
        return self.get_application(tenant_id, application_id)

    def delete_application(
        self, tenant_id: str, application_id: str
    ) -> bool:
        with self._lock:
            self._ensure_initialized()
            with self._connect() as conn:
                deleted = conn.execute(
                    "DELETE FROM applications "
                    "WHERE application_id = ? AND tenant_id = ?",
                    (application_id, tenant_id),
                )
                return deleted.rowcount > 0

    @staticmethod
    def _row_to_application(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "application_id": row["application_id"],
            "title": row["title"],
            "master_resume_id": row["master_resume_id"],
            "resume_version": row["resume_version"],
            "resume_snapshot": row["resume_snapshot"],
            "jd_text": row["jd_text"],
            "jd_url": row["jd_url"],
            "status": row["status"],
            "status_canonical": application_status_canonical(row["status"]),
            "latest_job_id": row["latest_job_id"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _ensure_initialized(self) -> None:
        super()._ensure_initialized(
            _MASTER_RESUME_SCHEMA + _APPLICATION_SCHEMA
        )


_APPLICATION_TO_JOB_STATUS = {
    "draft": "未投递",
    "applied": "已投递",
    "interview": "面试中",
    "offer": "已拿Offer",
    "rejected": "拒信",
    "withdrawn": "放弃",
}

_APPLIED_CANONICAL_STATES = ("applied", "interview", "offer")


def _application_applied_at(application: dict[str, Any]) -> str | None:
    """Format an application's updated_at as the job timeline ISO string."""
    updated_at = application.get("updated_at")
    if not updated_at:
        return None
    try:
        return time.strftime(
            "%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(updated_at))
        )
    except (TypeError, ValueError):
        return None


def merge_applications_into_jobs(
    application_store: ApplicationStore,
    job_store: JobLibraryStore,
    tenant_id: str,
) -> tuple[int, int]:
    """Migrate per-application pipeline state onto library jobs (G6).

    For every application of the tenant, locate the matching library job by
    normalized JD URL or JD-text dedupe key. When found and the job is still
    ``未投递``, copy the application status (and applied_at for applied
    states) onto the job. Applications without a matching library job, or
    whose job already moved past the initial state, are skipped.

    Returns ``(merged, skipped)``. Idempotent: re-running only merges
    applications whose job is still in the initial state.
    """
    merged = 0
    skipped = 0
    for application in application_store.list_applications(tenant_id):
        target = job_store.find_job_by_application_source(
            tenant_id,
            jd_url=application.get("jd_url"),
            jd_text=application.get("jd_text"),
        )
        if target is None:
            skipped += 1
            continue
        canonical = application_status_canonical(
            application.get("status") or ""
        )
        status_label = _APPLICATION_TO_JOB_STATUS.get(canonical)
        if status_label is None or canonical_status(target["status"]) != "draft":
            skipped += 1
            continue
        updates: dict[str, Any] = {"status": status_label}
        if canonical in _APPLIED_CANONICAL_STATES:
            applied_at = _application_applied_at(application)
            if applied_at is not None:
                updates["applied_at"] = applied_at
        job_store.update_job(tenant_id, target["job_id"], **updates)
        merged += 1
    return merged, skipped


# JobLibraryStore is defined in job_library.py but re-exported here so callers
# can treat the workspace module as the shared store namespace.
from .job_library import JobLibraryStore, canonical_status  # noqa: E402, F401
