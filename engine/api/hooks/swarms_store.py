"""Neon Postgres persistence and idempotent schema migration runner for Swarms agent runs.

Uses `DATABASE_URL` (standard Neon Postgres connection string) with short-lived
`psycopg` v3 connections suited to Neon serverless compute auto-suspend and
PgBouncer pooling. Never opens a database connection at import time so the rest
of `engine/api/app.py` boots cleanly even when `DATABASE_URL` is unset.
"""

from __future__ import annotations

import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

logger = logging.getLogger("symon.swarms.store")

DEFAULT_MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"
_MIGRATION_LOCK_KEY = 72914088312345  # Stable 64-bit advisory lock key for schema_migrations

_SELECT_RUN_COLUMNS = (
    "id, owner_user_id, owner_email, task, agent_name, model_name, "
    "status, result, error_message, created_at, started_at, completed_at, updated_at"
)


class SwarmsStoreConfigError(RuntimeError):
    """Raised when Neon Postgres configuration or driver is missing/invalid."""


class SwarmsStoreError(RuntimeError):
    """Raised when a PostgreSQL persistence operation fails (message is sanitized)."""


def _load_psycopg() -> tuple[Any, Any]:
    """Import psycopg and dict_row lazily to preserve optional runtime coupling."""
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:
        raise SwarmsStoreConfigError(
            "PostgreSQL driver 'psycopg' is not installed. Install with: pip install 'psycopg[binary]>=3.2.0'."
        ) from exc
    return psycopg, dict_row


def prepare_neon_dsn(raw_dsn: str | None) -> str:
    """Validate `DATABASE_URL` and ensure Neon hosts default to `sslmode=require`."""
    dsn = (raw_dsn or "").strip()
    if not dsn:
        raise SwarmsStoreConfigError("DATABASE_URL is not configured.")

    parsed = urlsplit(dsn)
    if parsed.scheme not in ("postgres", "postgresql"):
        raise SwarmsStoreConfigError("DATABASE_URL must use a postgres:// or postgresql:// scheme.")
    if not parsed.hostname:
        raise SwarmsStoreConfigError("DATABASE_URL is missing a database host.")

    host = parsed.hostname.lower()
    query_pairs = dict(parse_qsl(parsed.query, keep_blank_values=True))
    if host.endswith(".neon.tech") and "sslmode" not in query_pairs:
        query_pairs["sslmode"] = "require"
        dsn = urlunsplit(
            (parsed.scheme, parsed.netloc, parsed.path, urlencode(query_pairs), parsed.fragment)
        )
    return dsn


def _format_ts(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def serialize_run_row(row: dict[str, Any]) -> dict[str, Any]:
    """Convert a PostgreSQL row into the public API response shape."""
    return {
        "id": str(row["id"]),
        "task": str(row["task"]),
        "agent_name": str(row["agent_name"]),
        "model_name": str(row["model_name"]),
        "status": str(row["status"]),
        "result": None if row.get("result") is None else str(row["result"]),
        "error_message": None if row.get("error_message") is None else str(row["error_message"]),
        "created_at": _format_ts(row.get("created_at")),
        "started_at": _format_ts(row.get("started_at")),
        "completed_at": _format_ts(row.get("completed_at")),
        "updated_at": _format_ts(row.get("updated_at")),
    }


def apply_migrations(
    dsn: str | None = None,
    *,
    migrations_dir: Path | None = None,
    connect_timeout: int = 10,
) -> list[str]:
    """Apply all pending SQL migrations idempotently under a transaction advisory lock."""
    resolved_dsn = prepare_neon_dsn(dsn if dsn is not None else os.environ.get("DATABASE_URL"))
    mig_dir = Path(migrations_dir or DEFAULT_MIGRATIONS_DIR)
    if not mig_dir.is_dir():
        raise SwarmsStoreConfigError(f"Migrations directory does not exist: {mig_dir}")

    sql_files = sorted(p for p in mig_dir.iterdir() if p.is_file() and p.suffix == ".sql")
    psycopg, _ = _load_psycopg()

    applied_now: list[str] = []
    try:
        with psycopg.connect(resolved_dsn, connect_timeout=connect_timeout) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT pg_advisory_xact_lock(%s)", (_MIGRATION_LOCK_KEY,))
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                    )
                    """
                )
                cur.execute("SELECT version FROM schema_migrations")
                already_applied = {str(r[0]) for r in cur.fetchall()}

                for sql_path in sql_files:
                    version = sql_path.name
                    if version in already_applied:
                        continue
                    ddl = sql_path.read_text(encoding="utf-8")
                    cur.execute(ddl)
                    cur.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)",
                        (version,),
                    )
                    applied_now.append(version)
            conn.commit()
    except SwarmsStoreConfigError:
        raise
    except Exception as exc:
        logger.exception("Failed applying Swarms PostgreSQL migrations")
        raise SwarmsStoreError("Failed to initialize Swarms database schema.") from exc

    return applied_now


class SwarmsRunStore:
    """Thread-safe Neon Postgres repository for Swarms agent runs."""

    def __init__(
        self,
        dsn: str | None = None,
        *,
        migrations_dir: Path | None = None,
        connect_timeout: int = 10,
    ) -> None:
        self._explicit_dsn = dsn
        self._migrations_dir = Path(migrations_dir or DEFAULT_MIGRATIONS_DIR)
        self._connect_timeout = max(2, int(connect_timeout))
        self._schema_lock = threading.Lock()
        self._migrated_dsn: str | None = None

    def _resolve_dsn(self) -> str:
        raw = self._explicit_dsn if self._explicit_dsn is not None else os.environ.get("DATABASE_URL")
        return prepare_neon_dsn(raw)

    def ensure_schema(self) -> None:
        """Ensure migrations have run at least once for the active DATABASE_URL."""
        dsn = self._resolve_dsn()
        if self._migrated_dsn == dsn:
            return
        with self._schema_lock:
            if self._migrated_dsn == dsn:
                return
            apply_migrations(
                dsn,
                migrations_dir=self._migrations_dir,
                connect_timeout=self._connect_timeout,
            )
            self._migrated_dsn = dsn

    def _connect(self) -> Any:
        dsn = self._resolve_dsn()
        psycopg, dict_row = _load_psycopg()
        return psycopg.connect(dsn, connect_timeout=self._connect_timeout, row_factory=dict_row)

    def create_run(
        self,
        *,
        run_id: str,
        owner_user_id: int,
        owner_email: str,
        task: str,
        agent_name: str,
        system_prompt: str,
        model_name: str,
    ) -> dict[str, Any]:
        """Persist a newly queued Swarms agent run and return its serialized record."""
        normalized_id = str(uuid.UUID(run_id))
        self.ensure_schema()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        INSERT INTO swarms_runs (
                            id, owner_user_id, owner_email, task, agent_name,
                            system_prompt, model_name, status
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued')
                        RETURNING {_SELECT_RUN_COLUMNS}
                        """,
                        (
                            normalized_id,
                            int(owner_user_id),
                            owner_email.strip().lower()[:254],
                            task,
                            agent_name,
                            system_prompt,
                            model_name,
                        ),
                    )
                    row = cur.fetchone()
                conn.commit()
        except (SwarmsStoreConfigError, SwarmsStoreError):
            raise
        except Exception as exc:
            logger.exception("Failed creating Swarms run %s", normalized_id)
            raise SwarmsStoreError("Failed to persist Swarms run.") from exc

        if row is None:
            raise SwarmsStoreError("Failed to persist Swarms run.")
        return serialize_run_row(dict(row))

    def mark_running(self, run_id: str) -> dict[str, Any] | None:
        """Transition a queued run to `running` and stamp `started_at`."""
        normalized_id = str(uuid.UUID(run_id))
        self.ensure_schema()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        UPDATE swarms_runs
                        SET status = 'running',
                            started_at = NOW(),
                            updated_at = NOW()
                        WHERE id = %s
                        RETURNING {_SELECT_RUN_COLUMNS}
                        """,
                        (normalized_id,),
                    )
                    row = cur.fetchone()
                conn.commit()
        except (SwarmsStoreConfigError, SwarmsStoreError):
            raise
        except Exception as exc:
            logger.exception("Failed marking Swarms run %s as running", normalized_id)
            raise SwarmsStoreError("Failed to update Swarms run status.") from exc
        return serialize_run_row(dict(row)) if row is not None else None

    def mark_completed(self, run_id: str, *, result: str) -> dict[str, Any] | None:
        """Persist successful agent completion and result text."""
        normalized_id = str(uuid.UUID(run_id))
        self.ensure_schema()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        UPDATE swarms_runs
                        SET status = 'completed',
                            result = %s,
                            error_message = NULL,
                            completed_at = NOW(),
                            updated_at = NOW()
                        WHERE id = %s
                        RETURNING {_SELECT_RUN_COLUMNS}
                        """,
                        (result, normalized_id),
                    )
                    row = cur.fetchone()
                conn.commit()
        except (SwarmsStoreConfigError, SwarmsStoreError):
            raise
        except Exception as exc:
            logger.exception("Failed marking Swarms run %s as completed", normalized_id)
            raise SwarmsStoreError("Failed to persist Swarms run result.") from exc
        return serialize_run_row(dict(row)) if row is not None else None

    def mark_failed(self, run_id: str, *, error_message: str) -> dict[str, Any] | None:
        """Persist a sanitized failure reason without exposing raw internals."""
        normalized_id = str(uuid.UUID(run_id))
        self.ensure_schema()
        safe_msg = (error_message or "Agent execution failed.").strip()[:500]
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        UPDATE swarms_runs
                        SET status = 'failed',
                            error_message = %s,
                            completed_at = NOW(),
                            updated_at = NOW()
                        WHERE id = %s
                        RETURNING {_SELECT_RUN_COLUMNS}
                        """,
                        (safe_msg, normalized_id),
                    )
                    row = cur.fetchone()
                conn.commit()
        except (SwarmsStoreConfigError, SwarmsStoreError):
            raise
        except Exception as exc:
            logger.exception("Failed marking Swarms run %s as failed", normalized_id)
            raise SwarmsStoreError("Failed to record Swarms run failure.") from exc
        return serialize_run_row(dict(row)) if row is not None else None

    def get_run(
        self,
        run_id: str,
        *,
        owner_user_id: int | None = None,
        allow_any_owner: bool = False,
    ) -> dict[str, Any] | None:
        """Fetch a persisted run by UUID, enforcing per-user isolation unless admin."""
        try:
            normalized_id = str(uuid.UUID(str(run_id).strip()))
        except (ValueError, AttributeError):
            return None

        self.ensure_schema()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if allow_any_owner:
                        cur.execute(
                            f"SELECT {_SELECT_RUN_COLUMNS} FROM swarms_runs WHERE id = %s",
                            (normalized_id,),
                        )
                    else:
                        if owner_user_id is None:
                            return None
                        cur.execute(
                            f"SELECT {_SELECT_RUN_COLUMNS} FROM swarms_runs WHERE id = %s AND owner_user_id = %s",
                            (normalized_id, int(owner_user_id)),
                        )
                    row = cur.fetchone()
        except (SwarmsStoreConfigError, SwarmsStoreError):
            raise
        except Exception as exc:
            logger.exception("Failed fetching Swarms run %s", normalized_id)
            raise SwarmsStoreError("Failed to read Swarms run.") from exc

        return serialize_run_row(dict(row)) if row is not None else None
