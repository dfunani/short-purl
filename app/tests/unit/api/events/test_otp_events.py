"""Unit tests for OTP async event handlers."""

import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.otp import handle_otp_event
from app.mapping.models.otp import OTPSendRequest, OTPSendResponse
from app.mapping.types import OTPChannel
from app.tests.conftest import TEST_CELLPHONE, build_v2_session_response


def _event(
    session_id, application_id=TEST_CELLPHONE, channel: str | None = None
) -> dict:
    params = {
        "session_id": str(session_id),
        "application_id": application_id,
    }
    if channel is not None:
        params["channel"] = channel
    return {"params": params}


def _assert_send_request(
    mock_method: MagicMock,
    *,
    session_id,
    channel: OTPChannel,
    to: str = TEST_CELLPHONE,
) -> None:
    mock_method.assert_called_once()
    request = mock_method.call_args.args[0]
    assert isinstance(request, OTPSendRequest)
    assert request.session_id == session_id
    assert request.to == to
    assert request.channel == channel


@pytest.mark.unit
class TestHandleOtpEvent:
    @patch("app.api.events.otp.app_secrets")
    @patch("app.api.events.otp.SessionLocal")
    @patch("app.api.events.otp.get_otp_service")
    @patch("app.api.events.otp.get_session_service")
    def test_otp_enabled_sends_and_persists(
        self,
        mock_get_session_service: MagicMock,
        mock_get_otp_service: MagicMock,
        mock_session_local: MagicMock,
        mock_secrets: MagicMock,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        otp_data = OTPSendResponse(
            request_id="OTP123", status="pending", channel=OTPChannel.SMS
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_otp_svc = mock_get_otp_service.return_value
        mock_otp_svc.send_otp.return_value = otp_data
        mock_session_svc.update_session.return_value = session

        result = handle_otp_event(_event(session_id))

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session_id)
        _assert_send_request(
            mock_otp_svc.send_otp, session_id=session_id, channel=OTPChannel.SMS
        )
        mock_otp_svc.send_mock_otp.assert_not_called()
        mock_session_svc.update_session.assert_called_once_with(
            session_id, otp=otp_data.model_dump(mode="json")
        )

    @patch("app.api.events.otp.app_secrets")
    @patch("app.api.events.otp.SessionLocal")
    @patch("app.api.events.otp.get_otp_service")
    @patch("app.api.events.otp.get_session_service")
    def test_otp_disabled_uses_mock_send(
        self,
        mock_get_session_service: MagicMock,
        mock_get_otp_service: MagicMock,
        mock_session_local: MagicMock,
        mock_secrets: MagicMock,
    ) -> None:
        mock_secrets.is_otp_enabled = False
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        otp_data = OTPSendResponse(
            request_id="MOCK123", status="sent", channel=OTPChannel.SMS
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_otp_svc = mock_get_otp_service.return_value
        mock_otp_svc.send_mock_otp.return_value = otp_data
        mock_session_svc.update_session.return_value = session

        handle_otp_event(_event(session_id))

        mock_otp_svc.send_otp.assert_not_called()
        _assert_send_request(
            mock_otp_svc.send_mock_otp, session_id=session_id, channel=OTPChannel.SMS
        )
        mock_session_svc.update_session.assert_called_once_with(
            session_id, otp=otp_data.model_dump(mode="json")
        )

    @patch("app.api.events.otp.app_secrets")
    @patch("app.api.events.otp.SessionLocal")
    @patch("app.api.events.otp.get_otp_service")
    @patch("app.api.events.otp.get_session_service")
    def test_otp_enabled_uses_requested_channel(
        self,
        mock_get_session_service: MagicMock,
        mock_get_otp_service: MagicMock,
        mock_session_local: MagicMock,
        mock_secrets: MagicMock,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        otp_data = OTPSendResponse(
            request_id="OTP123", status="pending", channel=OTPChannel.WHATSAPP
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_otp_svc = mock_get_otp_service.return_value
        mock_otp_svc.send_otp.return_value = otp_data
        mock_session_svc.update_session.return_value = session

        handle_otp_event(_event(session_id, channel=OTPChannel.WHATSAPP.value))

        _assert_send_request(
            mock_otp_svc.send_otp, session_id=session_id, channel=OTPChannel.WHATSAPP
        )

    @patch("app.api.events.otp.app_secrets")
    @patch("app.api.events.otp.SessionLocal")
    @patch("app.api.events.otp.get_otp_service")
    @patch("app.api.events.otp.get_session_service")
    def test_otp_enabled_null_channel_falls_back_to_sms(
        self,
        mock_get_session_service: MagicMock,
        mock_get_otp_service: MagicMock,
        mock_session_local: MagicMock,
        mock_secrets: MagicMock,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        otp_data = OTPSendResponse(
            request_id="OTP123", status="pending", channel=OTPChannel.SMS
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_otp_svc = mock_get_otp_service.return_value
        mock_otp_svc.send_otp.return_value = otp_data
        mock_session_svc.update_session.return_value = session

        handle_otp_event(
            {
                "params": {
                    "session_id": str(session_id),
                    "application_id": TEST_CELLPHONE,
                    "channel": None,
                }
            }
        )

        _assert_send_request(
            mock_otp_svc.send_otp, session_id=session_id, channel=OTPChannel.SMS
        )
