"""Unit tests for OTPService integration client."""

from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.integration.otp import OTPService
from app.mapping.models.otp import OTPSendRequest, OTPSendResponse, OTPVerifyRequest
from app.mapping.types import OTPChannel
from app.utils.exceptions import OTPServiceError

_OTP_LAMBDA = "faas-otp-service-test"


def _send_request(
    to: str = "+27821234567",
    session_id: UUID | None = None,
    channel: OTPChannel = OTPChannel.SMS,
) -> OTPSendRequest:
    return OTPSendRequest(
        session_id=session_id or uuid4(),
        to=to,
        channel=channel,
    )


def _verify_request(
    to: str = "+27821234567",
    session_id: UUID | None = None,
    code: str = "123456",
) -> OTPVerifyRequest:
    return OTPVerifyRequest(
        session_id=session_id or uuid4(),
        to=to,
        code=code,
    )


def _otp_service(lambda_service: MagicMock | None = None) -> OTPService:
    with patch("app.integration.otp.app_secrets") as mock_secrets:
        mock_secrets.environment = "test"
        return OTPService(lambda_service or MagicMock())


def _expected_payload(
    async_function: str, request: OTPSendRequest | OTPVerifyRequest
) -> dict[str, Any]:
    return {
        "event_type": "async",
        "async_function": async_function,
        "params": request.model_dump(mode="json"),
    }


@pytest.mark.unit
class TestOTPServiceSend:
    """OTPService.send_otp — invokes otp_service Lambda and returns OTPSendResponse."""

    def test_send_mock_otp_returns_mocked_response(self) -> None:
        result = _otp_service().send_mock_otp(_send_request())

        assert isinstance(result, OTPSendResponse)
        assert result.request_id is not None
        assert UUID(result.request_id)
        assert result.status == "mocked"
        assert result.channel == OTPChannel.SMS

    def test_send_mock_otp_uses_requested_channel(self) -> None:
        result = _otp_service().send_mock_otp(
            _send_request(channel=OTPChannel.WHATSAPP)
        )

        assert result.channel == OTPChannel.WHATSAPP

    def test_send_otp_success(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "session_id": "abc",
            "request_id": "REQ123",
            "status": "pending",
            "channel": "sms",
        }
        service = _otp_service(mock_lambda)

        session_id = uuid4()
        request = _send_request(session_id=session_id)
        result = service.send_otp(request)

        mock_lambda.invoke_lambda_function_sync.assert_called_once_with(
            function_name=_OTP_LAMBDA,
            payload=_expected_payload("app.api.events.otp.send_otp", request),
        )
        assert result.request_id == "REQ123"
        assert result.status == "pending"
        assert result.channel == OTPChannel.SMS

    def test_send_otp_uses_requested_channel(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "session_id": "abc",
            "request_id": "REQ123",
            "status": "pending",
            "channel": OTPChannel.WHATSAPP.value,
        }
        service = _otp_service(mock_lambda)

        session_id = uuid4()
        request = _send_request(session_id=session_id, channel=OTPChannel.WHATSAPP)
        result = service.send_otp(request)

        payload = mock_lambda.invoke_lambda_function_sync.call_args.kwargs["payload"]
        assert payload["params"]["channel"] == "whatsapp"
        assert result.channel == OTPChannel.WHATSAPP

    def test_send_otp_null_channel_uses_requested_channel(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "session_id": "abc",
            "request_id": "REQ123",
            "status": "pending",
            "channel": None,
        }
        service = _otp_service(mock_lambda)

        result = service.send_otp(_send_request(channel=OTPChannel.WHATSAPP))

        assert result.channel == OTPChannel.WHATSAPP

    def test_send_otp_error_response_raises_otp_service_error(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "error": "Service unavailable",
            "status_code": 503,
        }
        service = _otp_service(mock_lambda)

        with pytest.raises(OTPServiceError, match="OTP send failed"):
            service.send_otp(_send_request())


@pytest.mark.unit
class TestOTPServiceVerify:
    """OTPService.verify_otp — invokes otp_service Lambda and returns bool."""

    def test_verify_otp_valid_returns_true(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "session_id": "abc",
            "status": "verified",
            "valid": True,
        }
        service = _otp_service(mock_lambda)

        session_id = uuid4()
        request = _verify_request(session_id=session_id, code="123456")
        result = service.verify_otp(request)

        mock_lambda.invoke_lambda_function_sync.assert_called_once_with(
            function_name=_OTP_LAMBDA,
            payload=_expected_payload("app.api.events.otp.verify_otp", request),
        )
        assert result is True

    def test_verify_otp_invalid_returns_false(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "session_id": "abc",
            "status": "pending",
            "valid": False,
        }
        service = _otp_service(mock_lambda)

        result = service.verify_otp(_verify_request(code="000000"))
        assert result is False

    def test_verify_otp_error_response_raises_otp_service_error(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "error": "Bad gateway",
            "status_code": 502,
        }
        service = _otp_service(mock_lambda)

        with pytest.raises(OTPServiceError, match="OTP verify failed"):
            service.verify_otp(_verify_request())
