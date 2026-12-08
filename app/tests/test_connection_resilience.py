"""Tests for HTTP pre-flight DB connect + one-shot retry (Mangum path).

The service is Flask-free: the Lambda dispatch uses the SQLAlchemy ``engine``
directly via ``ensure_db_connection`` and the rare-race auth failure on the HTTP
path is handled by FastAPI's ``db_auth_retry_exception_handler`` (503 +
Retry-After) rather than a Flask error handler.
"""

from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy.exc import OperationalError

import app as app_module
from app.database.connection_resilience import is_auth_error
from app.utils.exception_handlers import db_auth_retry_exception_handler


def _auth_error() -> OperationalError:
    orig = Exception('FATAL: password authentication failed for user "faasuser"')
    return OperationalError("SELECT 1", None, orig)


def _non_auth_error() -> OperationalError:
    orig = Exception('relation "foo" does not exist')
    return OperationalError("SELECT 1", None, orig)


def _http_event() -> dict[str, Any]:
    return {
        "httpMethod": "GET",
        "path": "/orchestrator/api/v1/health",
        "headers": {},
        "requestContext": {},
    }


def test_http_preflight_heals_runs_mangum_once_no_503(monkeypatch: MonkeyPatch) -> None:
    """An auth error in pre-flight is retried once; the second attempt succeeds."""
    mangum = MagicMock(return_value={"statusCode": 200, "body": "ok"})
    monkeypatch.setattr(app_module, "handler", mangum)

    preflight = MagicMock(side_effect=[_auth_error(), None])
    monkeypatch.setattr(app_module, "ensure_db_connection", preflight)

    result = app_module.lambda_handler(_http_event(), context=None)

    assert result == {"statusCode": 200, "body": "ok"}
    assert mangum.call_count == 1
    assert preflight.call_count == 2


def test_http_preflight_non_auth_error_not_retried(monkeypatch: MonkeyPatch) -> None:
    """A non-auth error is not retried and propagates."""
    mangum = MagicMock(return_value={"statusCode": 200, "body": "ok"})
    monkeypatch.setattr(app_module, "handler", mangum)

    preflight = MagicMock(side_effect=_non_auth_error())
    monkeypatch.setattr(app_module, "ensure_db_connection", preflight)

    with pytest.raises(OperationalError):
        app_module.lambda_handler(_http_event(), context=None)

    assert preflight.call_count == 1
    assert mangum.call_count == 0


def test_http_auth_error_from_view_returns_503() -> None:
    """The FastAPI handler converts a DB auth error raised in a route to 503."""
    fastapi_app = FastAPI()
    fastapi_app.add_exception_handler(OperationalError, db_auth_retry_exception_handler)  # type: ignore[arg-type]

    @fastapi_app.get("/boom")
    def _boom() -> None:
        raise _auth_error()

    client = TestClient(fastapi_app, raise_server_exceptions=False)
    response = client.get("/boom")

    assert response.status_code == 503
    assert response.headers["Retry-After"] == "1"


def test_is_auth_error_matches_password_failure() -> None:
    assert is_auth_error(_auth_error()) is True


def test_is_auth_error_ignores_non_auth_error() -> None:
    assert is_auth_error(_non_auth_error()) is False


def test_is_auth_error_none_returns_false() -> None:
    assert is_auth_error(None) is False


def test_is_auth_error_matches_pgcode() -> None:
    orig = MagicMock()
    orig.pgcode = "28P01"
    exc = OperationalError("SELECT 1", None, orig)
    assert is_auth_error(exc) is True


def test_is_auth_error_matches_sqlstate_diag() -> None:
    orig = MagicMock()
    orig.pgcode = None
    orig.diag = MagicMock(sqlstate="28P01")
    exc = OperationalError("SELECT 1", None, orig)
    assert is_auth_error(exc) is True


def test_is_auth_error_matches_no_password_hint() -> None:
    orig = Exception("no password supplied")
    assert is_auth_error(OperationalError("SELECT 1", None, orig)) is True


def test_register_connection_resilience_is_idempotent() -> None:
    from sqlalchemy import create_engine

    from app.database.connection_resilience import register_connection_resilience

    engine = create_engine("sqlite:///:memory:")
    register_connection_resilience(engine)
    register_connection_resilience(engine)
    assert getattr(engine, "_resilience_registered", False) is True


def test_register_connection_resilience_skips_listeners_for_sqlite(
    monkeypatch: MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine, event

    from app.database.connection_resilience import register_connection_resilience

    captured: list = []
    original_listens_for = event.listens_for

    def spy_listens_for(target, identifier):  # type: ignore[no-untyped-def]
        def decorate(fn):  # type: ignore[no-untyped-def]
            captured.append(identifier)
            return original_listens_for(target, identifier)(fn)

        return decorate

    monkeypatch.setattr(
        "app.database.connection_resilience.event.listens_for", spy_listens_for
    )

    engine = create_engine("sqlite:///:memory:")
    register_connection_resilience(engine)

    assert getattr(engine, "_resilience_registered", False) is True
    assert captured == []


def test_ensure_db_connection_executes_select() -> None:
    from sqlalchemy import create_engine

    from app.database.connection_resilience import ensure_db_connection

    engine = create_engine("sqlite:///:memory:")
    ensure_db_connection(engine)


def test_with_db_secret_refresh_retry_retries_auth_error(
    monkeypatch: MonkeyPatch,
) -> None:
    from app.database.connection_resilience import with_db_secret_refresh_retry

    calls = {"count": 0}

    @with_db_secret_refresh_retry
    def flaky() -> str:
        calls["count"] += 1
        if calls["count"] == 1:
            raise _auth_error()
        return "ok"

    assert flaky() == "ok"
    assert calls["count"] == 2


def test_with_db_secret_refresh_retry_does_not_retry_other_errors() -> None:
    from app.database.connection_resilience import with_db_secret_refresh_retry

    @with_db_secret_refresh_retry
    def boom() -> None:
        raise _non_auth_error()

    with pytest.raises(OperationalError):
        boom()


def test_db_auth_retry_exception_handler_non_auth_dbapi_reraises() -> None:
    from sqlalchemy.exc import DBAPIError

    orig = Exception("relation does not exist")
    exc = DBAPIError("SELECT 1", None, orig)

    async def _run() -> None:
        with pytest.raises(DBAPIError):
            await db_auth_retry_exception_handler(MagicMock(), exc)

    import asyncio

    asyncio.run(_run())


def test_do_connect_injects_live_credentials(monkeypatch: MonkeyPatch) -> None:
    from sqlalchemy import create_engine, event

    from app.database.connection_resilience import register_connection_resilience

    captured: list = []
    original_listens_for = event.listens_for

    def spy_listens_for(target, identifier):  # type: ignore[no-untyped-def]
        def decorate(fn):  # type: ignore[no-untyped-def]
            if identifier == "do_connect":
                captured.append(fn)
            return original_listens_for(target, identifier)(fn)

        return decorate

    monkeypatch.setattr(
        "app.database.connection_resilience.event.listens_for", spy_listens_for
    )
    monkeypatch.setattr(
        "app.database.connection_resilience.app_secrets",
        MagicMock(db_username="live-user", db_password="live-pass"),
    )

    engine = create_engine("postgresql+psycopg2://u:p@localhost/db")
    register_connection_resilience(engine)

    cparams: dict = {}
    captured[0](MagicMock(), MagicMock(), (), cparams)
    assert cparams["user"] == "live-user"
    assert cparams["password"] == "live-pass"


def test_handle_error_listener_refreshes_secrets_on_auth_failure(
    monkeypatch: MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine, event
    from sqlalchemy.engine.interfaces import ExceptionContext

    from app.database.connection_resilience import register_connection_resilience

    captured: list = []
    original_listens_for = event.listens_for

    def spy_listens_for(target, identifier):  # type: ignore[no-untyped-def]
        def decorate(fn):  # type: ignore[no-untyped-def]
            if identifier == "handle_error":
                captured.append(fn)
            return original_listens_for(target, identifier)(fn)

        return decorate

    monkeypatch.setattr(
        "app.database.connection_resilience.event.listens_for", spy_listens_for
    )

    engine = create_engine("postgresql+psycopg2://u:p@localhost/db")
    register_connection_resilience(engine)

    refresh = MagicMock()
    dispose = MagicMock()
    monkeypatch.setattr(
        "app.database.connection_resilience.refresh_app_secrets", refresh
    )
    engine.dispose = dispose

    assert captured
    ctx = MagicMock(spec=ExceptionContext)
    ctx.original_exception = _auth_error()
    ctx.engine = engine
    captured[0](ctx)

    refresh.assert_called_once()
    dispose.assert_called_once()


def test_handle_error_listener_ignores_non_auth_errors(
    monkeypatch: MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine, event
    from sqlalchemy.engine.interfaces import ExceptionContext

    from app.database.connection_resilience import register_connection_resilience

    captured: list = []
    original_listens_for = event.listens_for

    def spy_listens_for(target, identifier):  # type: ignore[no-untyped-def]
        def decorate(fn):  # type: ignore[no-untyped-def]
            if identifier == "handle_error":
                captured.append(fn)
            return original_listens_for(target, identifier)(fn)

        return decorate

    monkeypatch.setattr(
        "app.database.connection_resilience.event.listens_for", spy_listens_for
    )

    engine = create_engine("postgresql+psycopg2://u:p@localhost/db")
    register_connection_resilience(engine)

    ctx = MagicMock(spec=ExceptionContext)
    ctx.original_exception = _non_auth_error()
    ctx.engine = engine
    captured[0](ctx)


def test_handle_error_listener_swallows_refresh_failure(
    monkeypatch: MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine, event
    from sqlalchemy.engine.interfaces import ExceptionContext

    from app.database.connection_resilience import register_connection_resilience

    captured: list = []
    original_listens_for = event.listens_for

    def spy_listens_for(target, identifier):  # type: ignore[no-untyped-def]
        def decorate(fn):  # type: ignore[no-untyped-def]
            if identifier == "handle_error":
                captured.append(fn)
            return original_listens_for(target, identifier)(fn)

        return decorate

    monkeypatch.setattr(
        "app.database.connection_resilience.event.listens_for", spy_listens_for
    )
    monkeypatch.setattr(
        "app.database.connection_resilience.refresh_app_secrets",
        MagicMock(side_effect=RuntimeError("refresh failed")),
    )

    engine = create_engine("postgresql+psycopg2://u:p@localhost/db")
    register_connection_resilience(engine)

    ctx = MagicMock(spec=ExceptionContext)
    ctx.original_exception = _auth_error()
    ctx.engine = engine
    captured[0](ctx)


def test_handle_error_listener_swallows_dispose_failure(
    monkeypatch: MonkeyPatch,
) -> None:
    from sqlalchemy import create_engine, event
    from sqlalchemy.engine.interfaces import ExceptionContext

    from app.database.connection_resilience import register_connection_resilience

    captured: list = []
    original_listens_for = event.listens_for

    def spy_listens_for(target, identifier):  # type: ignore[no-untyped-def]
        def decorate(fn):  # type: ignore[no-untyped-def]
            if identifier == "handle_error":
                captured.append(fn)
            return original_listens_for(target, identifier)(fn)

        return decorate

    monkeypatch.setattr(
        "app.database.connection_resilience.event.listens_for", spy_listens_for
    )
    monkeypatch.setattr(
        "app.database.connection_resilience.refresh_app_secrets", MagicMock()
    )

    engine = create_engine("postgresql+psycopg2://u:p@localhost/db")
    register_connection_resilience(engine)
    engine.dispose = MagicMock(side_effect=RuntimeError("dispose failed"))

    ctx = MagicMock(spec=ExceptionContext)
    ctx.original_exception = _auth_error()
    ctx.engine = engine
    captured[0](ctx)
