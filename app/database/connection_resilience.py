from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any, TypeVar

from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import Dialect, ExceptionContext
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.pool import ConnectionPoolEntry

from app.config.secrets import app_secrets, refresh_app_secrets
from app.utils import logger

T = TypeVar("T")

PG_INVALID_PASSWORD_SQLSTATE = (
    "28P01"  # nosec B105 — PostgreSQL SQLSTATE, not a password
)

_AUTH_ERROR_HINTS = (
    "password authentication failed",
    "no password supplied",
)


def is_auth_error(exc: BaseException | None) -> bool:
    """Return True when ``exc`` looks like a credential / auth failure that
    refreshing secrets could fix."""
    if exc is None:
        return False

    orig = getattr(exc, "orig", None) or exc

    pgcode = getattr(orig, "pgcode", None) or getattr(exc, "pgcode", None)
    if pgcode == PG_INVALID_PASSWORD_SQLSTATE:
        return True

    sqlstate = getattr(getattr(orig, "diag", None), "sqlstate", None)
    if sqlstate == PG_INVALID_PASSWORD_SQLSTATE:
        return True

    message = str(orig).lower()
    return any(hint in message for hint in _AUTH_ERROR_HINTS)


def register_connection_resilience(engine: Engine) -> None:
    """Attach the do_connect / handle_error listeners to ``engine``.

    Idempotent: safe to call multiple times on the same engine; listeners are
    only registered once per engine instance. SQLite has no credential rotation,
    so this is a no-op for that dialect.
    """

    if getattr(engine, "_resilience_registered", False):
        return

    if engine.dialect.name == "sqlite":
        engine._resilience_registered = True  # type: ignore[attr-defined]
        logger.info("DB connection resilience skipped for SQLite")
        return

    @event.listens_for(engine, "do_connect")
    def _inject_live_credentials(
        dialect: Dialect,
        conn_rec: ConnectionPoolEntry,
        cargs: tuple[Any, ...],
        cparams: dict[str, Any],
    ) -> None:
        if app_secrets.db_username is not None:
            cparams["user"] = app_secrets.db_username
        if app_secrets.db_password is not None:
            cparams["password"] = app_secrets.db_password

    @event.listens_for(engine, "handle_error")
    def _on_db_error(ctx: ExceptionContext) -> None:
        original = ctx.original_exception
        if not is_auth_error(original):
            return

        logger.warning(
            f"DB auth failure detected ({type(original).__name__}); refreshing secrets and recycling pool"
        )

        try:
            refresh_app_secrets()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to refresh secrets after DB auth error")
            return

        try:
            if ctx.engine is not None:
                ctx.engine.dispose()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to dispose engine pool after DB auth error")

    engine._resilience_registered = True  # type: ignore[attr-defined]
    logger.info("DB connection resilience listeners registered")


def ensure_db_connection(engine: Engine) -> None:
    """Force-acquire a DB connection so a rotation auth error surfaces here
    (before handlers run any non-idempotent side effects) and can be
    transparently retried by ``with_db_secret_refresh_retry``."""
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


def with_db_secret_refresh_retry(fn: Callable[..., Any]) -> Callable[..., Any]:
    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (OperationalError, DBAPIError) as exc:
            if not is_auth_error(exc):
                raise
            logger.info("Retrying request once after DB credential refresh")
            return fn(*args, **kwargs)

    return wrapper
