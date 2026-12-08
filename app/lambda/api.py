"""Lambda-invokable Alembic migration helpers for the FastAPI S2O orchestrator.

Same public surface as Flask-Migrate services (upgrade / downgrade / current /
history), driven by ``alembic.command`` against the release SQLAlchemy engine.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text

from app.database import engine
from app.utils import logger

# PostgreSQL advisory lock ID for migrations.
# Use a unique ID per service to avoid conflicts with other faas apps.
MIGRATION_ADVISORY_LOCK_ID = 941028364

# Connection that holds the session-scoped advisory lock for the migrate call.
_lock_connection: Connection | None = None

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_ALEMBIC_INI = _PROJECT_ROOT / "migrations" / "alembic.ini"


def _alembic_config() -> Config:
    """Build Alembic Config with absolute paths (Lambda cwd is not reliable)."""
    cfg = Config(str(_ALEMBIC_INI))
    cfg.set_main_option("script_location", str(_PROJECT_ROOT / "migrations"))
    return cfg


def upgrade(revision: str = "head") -> None:
    """Run Alembic upgrade (module-level so unit tests can patch it)."""
    command.upgrade(_alembic_config(), revision)


def downgrade(revision: str = "-1") -> None:
    """Run Alembic downgrade (module-level so unit tests can patch it)."""
    command.downgrade(_alembic_config(), revision)


def _close_lock_connection(conn: Connection) -> None:
    """Best-effort unlock + close for a connection we still own."""
    try:
        conn.execute(
            text("SELECT pg_advisory_unlock(:lock_id)"),
            {"lock_id": MIGRATION_ADVISORY_LOCK_ID},
        )
    except Exception as unlock_err:
        logger.warning(f"Error unlocking migration lock during cleanup: {unlock_err}")
    try:
        conn.close()
    except Exception as close_err:
        logger.warning(f"Error closing migration lock connection: {close_err}")


def acquire_migration_lock() -> bool | None:
    """
    Acquire PostgreSQL advisory lock for migrations.

    Keeps the connection checked out until ``release_migration_lock`` so the
    session-scoped lock stays held while Alembic uses its own connections.

    Returns:
        True if lock was acquired,
        False if already held by another process,
        None if acquisition failed (e.g. DB unreachable).
    """
    global _lock_connection
    if _lock_connection is not None:
        logger.warning("Migration lock connection already held; releasing before re-acquire")
        release_migration_lock()

    conn: Connection | None = None
    try:
        conn = engine.connect()
        result = conn.execute(
            text("SELECT pg_try_advisory_lock(:lock_id)"),
            {"lock_id": MIGRATION_ADVISORY_LOCK_ID},
        )
        acquired = result.scalar()
        if acquired:
            _lock_connection = conn
            conn = None  # ownership transferred; release_migration_lock closes it
            logger.info(f"Advisory lock {MIGRATION_ADVISORY_LOCK_ID} acquired successfully")
            return True

        logger.warning(f"Advisory lock {MIGRATION_ADVISORY_LOCK_ID} is already held by another process")
        return False
    except Exception as e:
        logger.error(f"Error acquiring advisory lock: {e}")
        if _lock_connection is not None:
            try:
                _lock_connection.close()
            except Exception:
                pass  # nosec: B110
            _lock_connection = None
        return None
    finally:
        # Close any connection we still own (not acquired / error mid-acquire).
        if conn is not None:
            _close_lock_connection(conn)


def release_migration_lock() -> bool:
    """Release PostgreSQL advisory lock for migrations on the held connection."""
    global _lock_connection
    if _lock_connection is None:
        logger.warning(f"Advisory lock {MIGRATION_ADVISORY_LOCK_ID} was not held by this process")
        return False

    conn = _lock_connection
    try:
        result = conn.execute(
            text("SELECT pg_advisory_unlock(:lock_id)"),
            {"lock_id": MIGRATION_ADVISORY_LOCK_ID},
        )
        released = result.scalar()
        if released:
            logger.info(f"Advisory lock {MIGRATION_ADVISORY_LOCK_ID} released successfully")
        else:
            logger.warning(f"Advisory lock {MIGRATION_ADVISORY_LOCK_ID} was not held by this session")
        return bool(released)
    except Exception as e:
        logger.error(f"Error releasing advisory lock: {e}")
        return False
    finally:
        try:
            conn.close()
        except Exception as close_err:
            logger.warning(f"Error closing migration lock connection: {close_err}")
        _lock_connection = None


def _lock_conflict_or_error_response(lock_result: bool | None) -> dict[str, Any] | None:
    """Return a 409/500 response when the lock was not acquired, else None."""
    if lock_result is True:
        return None
    if lock_result is None:
        logger.error("Failed to acquire migration lock due to an unexpected error")
        return {
            "statusCode": 500,
            "body": json.dumps(
                {
                    "status": "error",
                    "message": "Failed to acquire migration lock. Check database connectivity.",
                }
            ),
        }
    logger.warning("Migration lock already acquired by another process")
    return {
        "statusCode": 409,
        "body": json.dumps(
            {
                "status": "error",
                "message": "Migration already in progress. Please wait for it to complete.",
            }
        ),
    }


def _get_script_directory() -> ScriptDirectory:
    return ScriptDirectory.from_config(_alembic_config())


def _get_current_revision() -> str | None:
    with engine.connect() as conn:
        mctx = MigrationContext.configure(conn)
        return mctx.get_current_revision()


def _get_history_entries() -> list[dict[str, Any]]:
    script = _get_script_directory()
    entries = []
    for rev in script.walk_revisions(base="base", head="head"):
        entries.append(
            {
                "revision": rev.revision,
                "down_revision": (
                    rev.down_revision if isinstance(rev.down_revision, str) else (rev.down_revision or [])
                ),
                "doc": (rev.doc or "").strip() or None,
                "branch_label": getattr(rev, "branch_label", None),
                "is_head": rev.is_head,
            }
        )
    return entries


def migrate_get_version_list(event: Any, context: Any = None) -> dict[str, Any]:
    try:
        entries = _get_history_entries()
        logger.info(f"Migration history: {len(entries)} entries")
        lines = []
        for e in entries:
            down = e["down_revision"]
            if isinstance(down, list):
                down = ", ".join(down) if down else "base"
            head_tag = " (head)" if e["is_head"] else ""
            doc = e["doc"] or "(no description)"
            lines.append(f"{down} -> {e['revision']}{head_tag}, {doc}")
        summary = "\n".join(lines) if lines else "(no revisions)"
        return {
            "statusCode": 200,
            "body": json.dumps(
                {
                    "versions": entries,
                    "summary": summary,
                    "status": "success",
                    "message": "Migration history retrieved successfully.",
                }
            ),
        }
    except Exception as e:
        logger.error(f"Error getting migration history: {e}")
        return {
            "statusCode": 500,
            "body": json.dumps(
                {
                    "status": "error",
                    "message": str(e),
                    "error_type": type(e).__name__,
                }
            ),
        }


def migrate_get_current_version(event: Any, context: Any = None) -> dict[str, Any]:
    try:
        current_rev = _get_current_revision()
        script = _get_script_directory() if current_rev else None
        doc = None
        is_head = False
        if script and current_rev:
            rev = script.get_revision(current_rev)
            doc = (rev.doc or "").strip() or None if rev else None
            head_rev = script.get_current_head()
            is_head = head_rev == current_rev if head_rev else False
        summary = f"{current_rev or '(none)'}" + (" (head)" if is_head else "")
        if doc:
            summary += f" - {doc}"
        return {
            "statusCode": 200,
            "body": json.dumps(
                {
                    "current": current_rev,
                    "description": doc,
                    "is_head": is_head,
                    "summary": summary,
                    "status": "success",
                    "message": "Current migration version retrieved successfully.",
                }
            ),
        }
    except Exception as e:
        logger.error(f"Error getting current migration version: {e}")
        return {
            "statusCode": 500,
            "body": json.dumps(
                {
                    "status": "error",
                    "message": str(e),
                    "error_type": type(e).__name__,
                }
            ),
        }


def _revision_info(rev_id: str | None) -> dict[str, Any]:
    if not rev_id:
        return {"revision": None, "description": None, "is_head": False}
    script = _get_script_directory()
    rev = script.get_revision(rev_id)
    head = script.get_current_head()
    doc = ((rev.doc or "").strip() or None) if rev else None
    return {
        "revision": rev_id,
        "description": doc,
        "is_head": rev_id == head if head else False,
    }


def migrate_downgrade(event: Any, context: Any = None) -> dict[str, Any]:
    lock_error = _lock_conflict_or_error_response(acquire_migration_lock())
    if lock_error:
        return lock_error
    try:
        event = event or {}
        if not isinstance(event, dict):
            return {
                "statusCode": 400,
                "body": json.dumps(
                    {
                        "status": "error",
                        "message": "Invalid event payload: expected a dict.",
                    }
                ),
            }
        revision = event.get("revision") or "-1"
        before_rev = _get_current_revision()
        before_info = _revision_info(before_rev)

        logger.info(f"Downgrading from {before_rev} to revision: {revision}")
        downgrade(revision=revision)

        after_rev = _get_current_revision()
        after_info = _revision_info(after_rev)
        logger.info(f"Migration downgraded: {before_rev} -> {after_rev}")

        before_label = before_rev or "(none)"
        after_label = after_rev or "(none)"
        summary = f"{before_label} -> {after_label}"
        if after_info.get("description"):
            summary += f" ({after_info['description']})"

        return {
            "statusCode": 200,
            "body": json.dumps(
                {
                    "before": before_info,
                    "after": after_info,
                    "summary": summary,
                    "status": "success",
                    "message": f"Migration downgraded successfully: {before_label} -> {after_label}",
                }
            ),
        }
    except Exception as e:
        logger.error(f"Error downgrading migration: {e}")
        return {
            "statusCode": 500,
            "body": json.dumps(
                {
                    "status": "error",
                    "message": str(e),
                    "error_type": type(e).__name__,
                }
            ),
        }
    finally:
        release_migration_lock()


def migrate_upgrade(event: Any, context: Any = None) -> dict[str, Any]:
    lock_error = _lock_conflict_or_error_response(acquire_migration_lock())
    if lock_error:
        return lock_error
    try:
        event = event or {}
        if not isinstance(event, dict):
            return {
                "statusCode": 400,
                "body": json.dumps(
                    {
                        "status": "error",
                        "message": "Invalid event payload: expected a dict.",
                    }
                ),
            }
        revision = event.get("revision") or "head"
        before_rev = _get_current_revision()
        before_info = _revision_info(before_rev)

        logger.info(f"Upgrading from {before_rev} to revision: {revision}")
        upgrade(revision=revision)

        after_rev = _get_current_revision()
        after_info = _revision_info(after_rev)
        logger.info(f"Migration upgraded: {before_rev} -> {after_rev}")

        before_label = before_rev or "(none)"
        after_label = after_rev or "(none)"
        summary = f"{before_label} -> {after_label}"
        if after_info.get("description"):
            summary += f" ({after_info['description']})"
        if after_info.get("is_head"):
            summary += " [head]"

        return {
            "statusCode": 200,
            "body": json.dumps(
                {
                    "before": before_info,
                    "after": after_info,
                    "summary": summary,
                    "status": "success",
                    "message": f"Migration upgraded successfully: {before_label} -> {after_label}",
                }
            ),
        }
    except Exception as e:
        logger.error(f"Error upgrading migration: {e}")
        return {
            "statusCode": 500,
            "body": json.dumps(
                {
                    "status": "error",
                    "message": str(e),
                    "error_type": type(e).__name__,
                }
            ),
        }
    finally:
        release_migration_lock()
