"""Unit tests for v2 OTP endpoints.

v2 FAAS journey only:
- POST /sessions/{id}/otp/verify
- POST /sessions/{id}/otp/resend
"""

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.factories import get_session_service
from app.mapping.models.responses.sessions import SessionResponse
from app.tests.conftest import build_v2_session_response
from app.utils.exceptions import (
    OTPServiceError,
    OTPVerificationError,
    SessionNotFoundError,
)


def _mock_session(session_id: UUID) -> SessionResponse:
    return build_v2_session_response(session_id=session_id)


@pytest.mark.unit
class TestV2VerifyOTP:
    """POST /orchestrator/api/v2/sessions/{id}/otp/verify."""

    def test_verify_otp_success_returns_session(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        verified_session = _mock_session(session_id)
        verified_session.otp = {
            "request_id": "OTP123",
            "verified_at": "2026-06-23T00:00:00",
        }

        mock_session_svc = MagicMock()
        mock_session_svc.verify_session_otp.return_value = verified_session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/otp/verify",
            json={"otp": "123456"},
        )

        assert response.status_code == 200
        assert response.json()["session_id"] == str(session_id)
        assert response.json()["session_type"] == "faas"
        mock_session_svc.verify_session_otp.assert_called_once_with(
            session_id, "123456"
        )

    def test_verify_otp_disabled_delegates_to_service(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)

        mock_session_svc = MagicMock()
        mock_session_svc.verify_session_otp.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/otp/verify",
            json={"otp": "123456"},
        )

        assert response.status_code == 200
        mock_session_svc.verify_session_otp.assert_called_once_with(
            session_id, "123456"
        )

    def test_verify_otp_invalid_code_returns_400(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.verify_session_otp.side_effect = OTPVerificationError(
            "Invalid or expired OTP"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/otp/verify",
            json={"otp": "000000"},
        )

        assert response.status_code == 400
        assert response.json()["error"] == "OTPVerificationError"

    def test_verify_otp_session_not_found_returns_404(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.verify_session_otp.side_effect = SessionNotFoundError(
            "Session not found"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/otp/verify",
            json={"otp": "123456"},
        )

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"

    def test_verify_otp_service_error_returns_500(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.verify_session_otp.side_effect = OTPServiceError(
            "OTP service down"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/otp/verify",
            json={"otp": "123456"},
        )

        assert response.status_code == 500
        assert response.json()["error"] == "OTPServiceError"


@pytest.mark.unit
class TestV2ResendOTP:
    """POST /orchestrator/api/v2/sessions/{id}/otp/resend."""

    def test_resend_otp_delegates_to_service(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)

        mock_session_svc = MagicMock()
        mock_session_svc.resend_session_otp.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(f"/orchestrator/api/v2/sessions/{session_id}/otp/resend")

        assert response.status_code == 200
        assert response.json()["session_id"] == str(session_id)
        mock_session_svc.resend_session_otp.assert_called_once_with(session_id)

    def test_resend_otp_session_not_found_returns_404(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.resend_session_otp.side_effect = SessionNotFoundError(
            "Session not found"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.post(f"/orchestrator/api/v2/sessions/{session_id}/otp/resend")

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"

    def test_resend_otp_service_error_returns_500(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.resend_session_otp.side_effect = OTPServiceError(
            "OTP service down"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.post(f"/orchestrator/api/v2/sessions/{session_id}/otp/resend")

        assert response.status_code == 500
        assert response.json()["error"] == "OTPServiceError"
