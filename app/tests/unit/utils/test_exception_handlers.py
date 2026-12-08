"""Unit tests for FastAPI exception handlers."""

import asyncio
from unittest.mock import patch

import pytest
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import DBAPIError, OperationalError
from starlette.exceptions import HTTPException

from app.utils.exception_handlers import (
    _operation_from_request,
    db_auth_retry_exception_handler,
    general_exception_handler,
    http_exception_handler,
    orchestrator_service_exception_handler,
    register_exception_handlers,
    validation_exception_handler,
)
from app.utils.exceptions import SessionUpdateError


def _request(path: str = "/") -> Request:
    return Request({"type": "http", "method": "GET", "path": path, "headers": []})


@pytest.mark.unit
class TestExceptionHandlers:
    def test_operation_from_request_paths(self) -> None:
        assert _operation_from_request(_request("/api/v2/sessions/otp/verify")) == "otp_verify"
        assert _operation_from_request(_request("/api/v2/sessions/otp/send")) == "otp_send"
        assert _operation_from_request(_request("/api/v1/sessions/evaluate")) == "evaluate"
        assert _operation_from_request(_request("/api/v1/documents")) == "document_upload"
        assert _operation_from_request(_request("/api/v1/webhooks/doc-to-data")) == "webhook"
        assert _operation_from_request(_request("/api/v2/sessions/merchant")) == "merchant"
        assert _operation_from_request(_request("/api/v2/sessions/offer")) == "offer"
        assert _operation_from_request(_request("/api/v1/sessions")) == "session"
        assert _operation_from_request(_request("/health")) == "http"

    @patch("app.utils.exception_handlers.alert_orchestrator_failure", return_value=False)
    def test_http_exception_handler(self, _mock_alert) -> None:
        response = asyncio.run(http_exception_handler(_request(), HTTPException(status_code=404, detail="missing")))
        assert response.status_code == 404
        assert b"missing" in response.body

    def test_validation_exception_handler(self) -> None:
        exc = RequestValidationError(errors=[{"loc": ["body"], "msg": "field required", "type": "missing"}])
        response = asyncio.run(validation_exception_handler(_request(), exc))
        assert response.status_code == 422

    @patch("app.utils.exception_handlers.alert_orchestrator_failure", return_value=False)
    def test_orchestrator_service_exception_handler(self, _mock_alert) -> None:
        exc = SessionUpdateError("boom")
        response = asyncio.run(orchestrator_service_exception_handler(_request(), exc))
        assert response.status_code == 409

    @patch("app.utils.exception_handlers.alert_db_auth_retry", return_value=True)
    def test_db_auth_retry_exception_handler_auth_error(self, mock_alert) -> None:
        orig = Exception('password authentication failed for user "u"')
        exc = OperationalError("SELECT 1", None, orig)
        response = asyncio.run(db_auth_retry_exception_handler(_request(), exc))
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "1"
        mock_alert.assert_called_once_with()

    def test_db_auth_retry_exception_handler_non_auth_reraises(self) -> None:
        orig = Exception("relation does not exist")
        exc = OperationalError("SELECT 1", None, orig)
        with pytest.raises(OperationalError):
            asyncio.run(db_auth_retry_exception_handler(_request(), exc))

    @patch("app.utils.exception_handlers.alert_orchestrator_failure", return_value=False)
    def test_general_exception_handler(self, _mock_alert) -> None:
        response = asyncio.run(general_exception_handler(_request(), RuntimeError("unexpected")))
        assert response.status_code == 500
        assert b"unexpected error" in response.body.lower()

    def test_register_exception_handlers(self) -> None:
        from fastapi import FastAPI

        app = FastAPI()
        register_exception_handlers(app)
        assert HTTPException in app.exception_handlers
        assert DBAPIError in app.exception_handlers
