"""Abuse controls on the public FAAS sign-up journey (MCAZA-2168).

Covers the patterns seen on 19 Nov 2026: fake phone numbers such as "+27zz9qartex",
repeated OTP sends, repeated wrong OTP guesses, the test ID 8501019999001 and
Salesforce opportunities created without business details.
"""

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.otp import handle_otp_event
from app.database.serialisers.sessions import SessionSerialiser
from app.mapping.models.otp import OTPSendResponse
from app.mapping.models.requests.sessions import (
    CreateSessionRequest,
    UpdateSessionMerchantRequest,
)
from app.mapping.models.sessions import UpdateSessionData
from app.mapping.types import EntityType, OpportunityStage, OTPChannel, SessionType
from app.services.merchant import MerchantService
from app.services.sessions import SessionService
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_ID_NUMBER,
    build_v2_session_response,
)
from app.utils.abuse import (
    OTP_MAX_SENDS_PER_WINDOW,
    OTP_MAX_VERIFY_ATTEMPTS,
    find_blocked_marker,
    otp_verification_is_fresh,
    recent_otp_sends,
)
from app.utils.exceptions import (
    OrchestratorServiceError,
    OTPLimitExceededError,
    OTPServiceError,
    OTPVerificationError,
    SessionCreationError,
    SessionUpdateError,
)


def _create_request(
    application_id: str, session_type: SessionType = SessionType.FAAS
) -> CreateSessionRequest:
    return CreateSessionRequest(
        partner_id=uuid4(),
        merchant_id="RC-1" if session_type == SessionType.SALESFORCE else None,
        application_id=application_id,
        opportunity_id=None,
        session_type=session_type,
        otp_channel=None,
        consent={"text": "I agree"},
    )


def _merchant_request(**overrides: Any) -> UpdateSessionMerchantRequest:
    values: dict[str, Any] = {
        "id_number": TEST_ID_NUMBER,
        "company_registration_number": None,
        "entity_type": EntityType.SOLE_PROPRIETORSHIP,
        "entity_name": "Test Trader",
        "industry_group": None,
        "industry": None,
    }
    values.update(overrides)
    return UpdateSessionMerchantRequest(**values)


def _session_service() -> tuple[SessionService, MagicMock]:
    otp_service = MagicMock()
    service = SessionService(MagicMock(), MagicMock(), otp_service)
    return service, otp_service


@pytest.mark.unit
class TestPhoneNumberValidation:
    @pytest.mark.parametrize(
        "application_id", [TEST_CELLPHONE, "+27612345678", "+27712345678"]
    )
    def test_accepts_sa_mobile_numbers(self, application_id: str) -> None:
        assert _create_request(application_id).application_id == application_id

    @pytest.mark.parametrize(
        "application_id",
        [
            "+27zz9qartex",
            "+27zz9qartexOTP1",
            "zz9qartex-nonphone",
            "0821234567",
            "+2782123456",
            "+278212345678",
            "+27121234567",
            "",
        ],
    )
    def test_rejects_invalid_numbers_before_any_otp_is_sent(
        self, application_id: str
    ) -> None:
        with pytest.raises(SessionCreationError):
            _create_request(application_id)

    def test_salesforce_application_ids_are_not_phone_numbers(self) -> None:
        request = _create_request("a0B8d00000XyZ12", SessionType.SALESFORCE)
        assert request.application_id == "a0B8d00000XyZ12"


@pytest.mark.unit
class TestBlockedTestValues:
    @pytest.mark.parametrize(
        "value", ["zz9qartex", "ZZ9QARTEX0000", "+27zz9qartexID2", "8501019999001"]
    )
    def test_markers_are_found(self, value: str) -> None:
        assert find_blocked_marker(value) is not None

    def test_normal_values_pass(self) -> None:
        assert (
            find_blocked_marker(TEST_CELLPHONE, TEST_ID_NUMBER, "Test Trader", None, 5)
            is None
        )

    def test_incident_id_number_is_rejected(self) -> None:
        # 8501019999001 passes the SA ID checksum, so it needs the blocklist.
        with pytest.raises(SessionUpdateError, match="blocked"):
            _merchant_request(id_number="8501019999001")

    def test_marker_in_entity_name_is_rejected(self) -> None:
        with pytest.raises(SessionUpdateError, match="blocked"):
            _merchant_request(entity_name="ZZ9QARTEX0000")

    def test_marker_in_extra_field_is_rejected(self) -> None:
        with pytest.raises(SessionUpdateError, match="blocked"):
            _merchant_request(first_name="zz9qartex")


@pytest.mark.unit
class TestOtpVerificationFreshness:
    def test_fresh_within_ttl(self) -> None:
        now = datetime.now()
        assert (
            otp_verification_is_fresh(
                (now - timedelta(minutes=30)).isoformat(), now, 60
            )
            is True
        )

    def test_stale_outside_ttl(self) -> None:
        now = datetime.now()
        assert (
            otp_verification_is_fresh((now - timedelta(hours=2)).isoformat(), now, 60)
            is False
        )

    def test_ttl_zero_disables_expiry(self) -> None:
        now = datetime.now()
        assert otp_verification_is_fresh("2020-01-01T00:00:00", now, 0) is True

    def test_missing_or_invalid_is_stale(self) -> None:
        now = datetime.now()
        assert otp_verification_is_fresh(None, now, 60) is False
        assert otp_verification_is_fresh("", now, 60) is False
        assert otp_verification_is_fresh("not-a-timestamp", now, 60) is False


@pytest.mark.unit
class TestOtpSendLimit:
    def test_records_send_and_clears_previous_verification(self) -> None:
        service, _ = _session_service()
        session = build_v2_session_response(
            otp_data={
                "request_id": "OTP1",
                "verified_at": "2026-11-19T06:50:00",
                "failed_attempts": 3,
            },
        )

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(
                service, "update_session", return_value=session
            ) as mock_update,
        ):
            service.record_otp_send(session)

        otp = mock_update.call_args.kwargs["otp"]
        assert "verified_at" not in otp
        assert "failed_attempts" not in otp
        assert otp["status"] == "pending"
        assert otp["request_id"] == "OTP1"
        assert len(otp["sent_at"]) == 1

    def test_blocks_after_max_sends_in_window(self) -> None:
        service, _ = _session_service()
        recent = [datetime.now().isoformat()] * OTP_MAX_SENDS_PER_WINDOW
        session = build_v2_session_response(otp_data={"sent_at": recent})

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(service, "update_session") as mock_update,
            pytest.raises(OTPLimitExceededError),
        ):
            service.record_otp_send(session)

        mock_update.assert_not_called()

    def test_sends_outside_window_are_ignored(self) -> None:
        service, _ = _session_service()
        old = [
            (datetime.now() - timedelta(days=2)).isoformat()
        ] * OTP_MAX_SENDS_PER_WINDOW
        session = build_v2_session_response(otp_data={"sent_at": old})

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(
                service, "update_session", return_value=session
            ) as mock_update,
        ):
            service.record_otp_send(session)

        assert len(mock_update.call_args.kwargs["otp"]["sent_at"]) == 1

    def test_corrupt_sent_at_entries_are_skipped(self) -> None:
        now = datetime.now()
        recent = recent_otp_sends(
            {
                "sent_at": [
                    "not-a-timestamp",
                    None,
                    (now - timedelta(hours=1)).isoformat(),
                ]
            },
            now,
        )
        assert recent == [(now - timedelta(hours=1)).isoformat()]

    @patch("app.services.sessions.app_secrets")
    def test_create_session_resend_is_limited(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        service, _ = _session_service()
        lambda_service = service.lambda_service
        session = build_v2_session_response(
            otp_data={"sent_at": [datetime.now().isoformat()] * 5}
        )

        with (
            patch.object(service, "get_session", return_value=session),
            pytest.raises(OTPLimitExceededError),
        ):
            service.invoke_send_otp(session, OTPChannel.SMS)

        lambda_service.invoke_lambda_function_async.assert_not_called()  # type: ignore[attr-defined]

    @patch("app.services.sessions.app_secrets")
    def test_resend_is_limited(self, mock_secrets: MagicMock) -> None:
        mock_secrets.is_otp_enabled = True
        service, otp_service = _session_service()
        session = build_v2_session_response(
            otp_data={"sent_at": [datetime.now().isoformat()] * 5}
        )

        with (
            patch.object(service, "get_session", return_value=session),
            pytest.raises(OTPLimitExceededError),
        ):
            service.resend_session_otp(session.session_id)

        otp_service.send_otp.assert_not_called()

    @patch("app.services.sessions.app_secrets")
    def test_failed_provider_send_releases_reservation(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.is_otp_enabled = True
        service, otp_service = _session_service()
        otp_service.send_otp.side_effect = OTPServiceError("provider down")
        session = build_v2_session_response(
            otp_data={"sent_at": ["2026-11-27T10:00:00"]}
        )

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(service, "record_otp_send", return_value=session),
            patch.object(service, "release_last_otp_send") as mock_release,
            pytest.raises(OTPServiceError),
        ):
            service.resend_session_otp(session.session_id)

        mock_release.assert_called_once_with(session.session_id)

    @patch("app.services.sessions.app_secrets")
    def test_failed_lambda_invoke_releases_reservation(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        service, _ = _session_service()
        service.lambda_service.invoke_lambda_function_async.side_effect = (
            OrchestratorServiceError("invoke failed")
        )
        session = build_v2_session_response()

        with (
            patch.object(service, "record_otp_send", return_value=session),
            patch.object(service, "release_last_otp_send") as mock_release,
            pytest.raises(OrchestratorServiceError),
        ):
            service.invoke_send_otp(session, OTPChannel.SMS)

        mock_release.assert_called_once_with(session.session_id)


@pytest.mark.unit
class TestOtpGuessLimit:
    @patch("app.services.sessions.app_secrets")
    def test_locks_after_max_wrong_guesses(self, mock_secrets: MagicMock) -> None:
        mock_secrets.is_otp_enabled = True
        service, otp_service = _session_service()
        session = build_v2_session_response(
            otp_data={"failed_attempts": OTP_MAX_VERIFY_ATTEMPTS}
        )

        with (
            patch.object(service, "get_session", return_value=session),
            pytest.raises(OTPLimitExceededError),
        ):
            service.verify_session_otp(session.session_id, "123456")

        otp_service.verify_otp.assert_not_called()

    @patch("app.services.sessions.app_secrets")
    def test_wrong_guess_increments_counter(self, mock_secrets: MagicMock) -> None:
        mock_secrets.is_otp_enabled = True
        service, otp_service = _session_service()
        otp_service.verify_otp.return_value = False
        session = build_v2_session_response(otp_data={"failed_attempts": 2})

        with (
            patch.object(service, "get_session", return_value=session),
            patch.object(
                service, "update_session", return_value=session
            ) as mock_update,
            pytest.raises(OTPVerificationError),
        ):
            service.verify_session_otp(session.session_id, "000000")

        assert mock_update.call_args.kwargs["otp"]["failed_attempts"] == 3


@pytest.mark.unit
class TestOtpEventKeepsSendHistory:
    @patch("app.api.events.otp.app_secrets")
    @patch("app.api.events.otp.SessionLocal")
    @patch("app.api.events.otp.get_otp_service")
    @patch("app.api.events.otp.get_session_service")
    def test_merges_provider_response_into_existing_otp(
        self,
        mock_get_session_service: MagicMock,
        mock_get_otp_service: MagicMock,
        _session_local: MagicMock,
        mock_secrets: MagicMock,
    ) -> None:
        mock_secrets.is_otp_enabled = True
        session = build_v2_session_response(
            otp_data={"sent_at": ["2026-11-27T10:00:00"]}
        )
        session_service = mock_get_session_service.return_value
        session_service.get_session.return_value = session
        session_service.update_session.return_value = session
        mock_get_otp_service.return_value.send_otp.return_value = OTPSendResponse(
            request_id="OTP9", status="pending", channel=OTPChannel.SMS
        )

        handle_otp_event(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "application_id": TEST_CELLPHONE,
                }
            }
        )

        otp = session_service.update_session.call_args.kwargs["otp"]
        assert otp["sent_at"] == ["2026-11-27T10:00:00"]
        assert otp["request_id"] == "OTP9"


@pytest.mark.unit
class TestOpportunityRequiresBusinessDetails:
    @patch("app.services.merchant.app_secrets")
    def test_session_without_business_details_is_rejected(
        self, _secrets: MagicMock
    ) -> None:
        crm_service = MagicMock()
        service = MerchantService(
            MagicMock(), MagicMock(), MagicMock(), crm_service, MagicMock()
        )
        session = build_v2_session_response(merchant_id="merchant-1", merchant=None)

        with pytest.raises(
            OrchestratorServiceError, match="Business details are required"
        ):
            service.process_crm_opportunity(
                session, OpportunityStage.INVALID_BANK_STATEMENTS
            )

        crm_service.create_opportunity.assert_not_called()
        crm_service.create_mock_opportunity.assert_not_called()


@pytest.mark.unit
class TestSessionUpdateLogging:
    @patch("app.database.serialisers.sessions.logger")
    def test_logs_field_names_not_values(self, mock_logger: MagicMock) -> None:
        db = MagicMock()
        serialiser = SessionSerialiser(db)
        session_row = MagicMock()
        presigned_url = (
            "https://bucket.s3.amazonaws.com/doc.pdf?x-amz-security-token=secret"
        )

        with patch.object(serialiser, "get_existing_data", return_value=session_row):
            serialiser.update_existing_record(
                uuid4(),
                UpdateSessionData(data={"uploads": [{"presigned_url": presigned_url}]}),
            )

        logged = str(mock_logger.info.call_args_list)
        assert "Session Data Updated" in logged
        assert presigned_url not in logged
        assert "x-amz-security-token" not in logged
