"""Unit tests for v2-only SessionService behaviour (OTP verify and resend)."""

from unittest.mock import Mock, patch
from uuid import UUID, uuid4

import pytest

from app.mapping.models.otp import OTPSendRequest, OTPSendResponse, OTPVerifyRequest
from app.mapping.models.responses.sessions import SessionResponse
from app.mapping.types import OTPChannel
from app.services.sessions import SessionService
from app.tests.conftest import TEST_CELLPHONE, build_v2_session_response
from app.utils.exceptions import OTPVerificationError, SessionNotFoundError


def _assert_send_request(
    mock_method: Mock,
    *,
    session_id: UUID,
    channel: OTPChannel,
    to: str = TEST_CELLPHONE,
) -> None:
    mock_method.assert_called_once()
    request = mock_method.call_args.args[0]
    assert isinstance(request, OTPSendRequest)
    assert request.session_id == session_id
    assert request.to == to
    assert request.channel == channel


def _session_service(otp_service: Mock | None = None) -> SessionService:
    return SessionService(Mock(), Mock(), otp_service or Mock())


@pytest.mark.unit
class TestV2SessionServiceOTP:
    """OTP verification is v2 FAAS journey only."""

    @pytest.fixture
    def session_id(self) -> UUID:
        return uuid4()

    @pytest.fixture
    def session_response(self, session_id: UUID) -> SessionResponse:
        return build_v2_session_response(
            session_id=session_id,
            otp=True,
            otp_data={"request_id": "OTP123"},
        )

    @patch("app.services.sessions.app_secrets")
    def test_verify_session_otp_success(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        mock_otp = Mock()
        mock_otp.verify_otp.return_value = True

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(
                service, "update_session", return_value=session_response
            ) as mock_update,
        ):
            result = service.verify_session_otp(session_id, "123456")

        assert isinstance(result, SessionResponse)
        mock_otp.verify_otp.assert_called_once()
        verify_request = mock_otp.verify_otp.call_args.args[0]
        assert isinstance(verify_request, OTPVerifyRequest)
        assert verify_request.session_id == session_id
        assert verify_request.to == TEST_CELLPHONE
        assert verify_request.code == "123456"
        mock_update.assert_called_once()
        otp = mock_update.call_args.kwargs["otp"]
        assert otp["status"] == "approved"
        assert "verified_at" in otp

    @patch("app.services.sessions.app_secrets")
    def test_verify_session_otp_disabled_short_circuits(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = False
        mock_otp = Mock()

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(
                service, "update_session", return_value=session_response
            ) as mock_update,
        ):
            service.verify_session_otp(session_id, "123456")

        mock_otp.verify_otp.assert_not_called()
        mock_update.assert_called_once()
        otp = mock_update.call_args.kwargs["otp"]
        assert otp["status"] == "approved"
        assert "verified_at" in otp

    @patch("app.services.sessions.app_secrets")
    def test_verify_session_otp_invalid_raises(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        mock_otp = Mock()
        mock_otp.verify_otp.return_value = False

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(
                service, "update_session", return_value=session_response
            ) as mock_update,
        ):
            with pytest.raises(OTPVerificationError):
                service.verify_session_otp(session_id, "000000")

        mock_update.assert_called_once_with(
            session_id, lock=False, otp={"request_id": "OTP123", "failed_attempts": 1}
        )

    def test_verify_session_otp_session_not_found_raises(
        self, session_id: UUID
    ) -> None:
        service = _session_service()
        with patch.object(
            service,
            "get_session",
            side_effect=SessionNotFoundError("Session not found"),
        ):
            with pytest.raises(SessionNotFoundError):
                service.verify_session_otp(session_id, "123456")

    @patch("app.services.sessions.app_secrets")
    def test_resend_session_otp_sends_to_application_id(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        otp_data = OTPSendResponse(
            request_id="OTP456", status="pending", channel=OTPChannel.SMS
        )
        mock_otp = Mock()
        mock_otp.send_otp.return_value = otp_data

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(service, "record_otp_send", return_value=session_response),
            patch.object(
                service, "update_session", return_value=session_response
            ) as mock_update,
        ):
            result = service.resend_session_otp(session_id)

        assert result is session_response
        _assert_send_request(
            mock_otp.send_otp,
            session_id=session_id,
            channel=OTPChannel.SMS,
        )
        mock_otp.send_mock_otp.assert_not_called()
        mock_update.assert_called_once_with(
            session_id, otp={"request_id": "OTP123", **otp_data.model_dump(mode="json")}
        )

    @patch("app.services.sessions.app_secrets")
    def test_resend_session_otp_uses_stored_channel(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        session_response.otp_channel = OTPChannel.WHATSAPP
        otp_data = OTPSendResponse(
            request_id="OTP456", status="pending", channel=OTPChannel.WHATSAPP
        )
        mock_otp = Mock()
        mock_otp.send_otp.return_value = otp_data

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(service, "update_session", return_value=session_response),
        ):
            service.resend_session_otp(session_id)

        _assert_send_request(
            mock_otp.send_otp,
            session_id=session_id,
            channel=OTPChannel.WHATSAPP,
        )

    @patch("app.services.sessions.app_secrets")
    def test_resend_session_otp_null_channel_falls_back_to_sms(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        session_response.otp_channel = None
        otp_data = OTPSendResponse(
            request_id="OTP456", status="pending", channel=OTPChannel.SMS
        )
        mock_otp = Mock()
        mock_otp.send_otp.return_value = otp_data

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(service, "update_session", return_value=session_response),
        ):
            service.resend_session_otp(session_id)

        _assert_send_request(
            mock_otp.send_otp,
            session_id=session_id,
            channel=OTPChannel.SMS,
        )

    @patch("app.services.sessions.app_secrets")
    def test_resend_session_otp_disabled_uses_mock(
        self,
        mock_secrets: Mock,
        session_id: UUID,
        session_response: SessionResponse,
    ) -> None:
        mock_secrets.is_otp_enabled = False
        otp_data = OTPSendResponse(
            request_id="OTP456", status="mocked", channel=OTPChannel.SMS
        )
        mock_otp = Mock()
        mock_otp.send_mock_otp.return_value = otp_data

        service = _session_service(mock_otp)
        with (
            patch.object(service, "get_session", return_value=session_response),
            patch.object(service, "record_otp_send", return_value=session_response),
            patch.object(
                service, "update_session", return_value=session_response
            ) as mock_update,
        ):
            service.resend_session_otp(session_id)

        mock_otp.send_otp.assert_not_called()
        _assert_send_request(
            mock_otp.send_mock_otp,
            session_id=session_id,
            channel=OTPChannel.SMS,
        )
        mock_update.assert_called_once_with(
            session_id, otp={"request_id": "OTP123", **otp_data.model_dump(mode="json")}
        )

    def test_resend_session_otp_session_not_found_raises(
        self, session_id: UUID
    ) -> None:
        service = _session_service()
        with patch.object(
            service,
            "get_session",
            side_effect=SessionNotFoundError("Session not found"),
        ):
            with pytest.raises(SessionNotFoundError):
                service.resend_session_otp(session_id)
