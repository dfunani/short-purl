"""OTP must be verified on FAAS sessions before any merchant, document, CRM or offer step.

Regression tests for MCAZA-2168: on 19 Nov 2026 sessions that never passed OTP
verification still submitted business details, uploaded documents, evaluated and
created Salesforce opportunities.
"""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.mapping.models.documents import CreateDocumentsData
from app.mapping.models.requests.documents import UploadDocumentsRequest
from app.mapping.models.requests.sessions import (
    UpdateSessionMerchantIdRequest,
    UpdateSessionMerchantRequest,
)
from app.mapping.models.responses.sessions import SessionResponse
from app.mapping.types import EntityType, OpportunityStage, SessionStatus
from app.services.documents import DocumentsService
from app.services.merchant import MerchantService
from app.services.merchant_session import MerchantSessionService
from app.services.sessions import SessionService
from app.tests.conftest import (
    TEST_ID_NUMBER,
    build_v1_salesforce_session_response,
    build_v2_session_response,
)
from app.utils.exceptions import OTPNotVerifiedError


def _unverified_session() -> SessionResponse:
    return build_v2_session_response(
        session_id=uuid4(), otp=False, merchant_id="merchant-1"
    )


def _merchant_request() -> UpdateSessionMerchantRequest:
    return UpdateSessionMerchantRequest(
        id_number=TEST_ID_NUMBER,
        entity_type=EntityType.SOLE_PROPRIETORSHIP,
        entity_name="Test Trader",
        company_registration_number=None,
        industry_group=None,
        industry=None,
    )


def _merchant_session_service(
    session: SessionResponse,
) -> tuple[MerchantSessionService, MagicMock, MagicMock]:
    session_service = MagicMock()
    session_service.get_session.return_value = session
    lambda_service = MagicMock()
    return (
        MerchantSessionService(session_service, lambda_service),
        session_service,
        lambda_service,
    )


@pytest.mark.unit
class TestRequireOtpVerified:
    def test_unverified_session_raises(self) -> None:
        with pytest.raises(OTPNotVerifiedError):
            _unverified_session().require_otp_verified()

    def test_verified_session_passes(self) -> None:
        build_v2_session_response(otp=True).require_otp_verified()

    def test_expired_otp_raises(self) -> None:
        stale = (datetime.now() - timedelta(hours=25)).isoformat()
        session = build_v2_session_response(
            otp=True,
            otp_data={"verified_at": stale},
        )
        with pytest.raises(OTPNotVerifiedError, match="expired"):
            session.require_otp_verified()

    @patch("app.mapping.models.responses.sessions.app_secrets")
    def test_expired_otp_passes_when_ttl_disabled(self, secrets: MagicMock) -> None:
        secrets.otp_verified_ttl_minutes = 0
        stale = (datetime.now() - timedelta(days=30)).isoformat()
        build_v2_session_response(
            otp=True,
            otp_data={"verified_at": stale},
        ).require_otp_verified()

    def test_salesforce_session_does_not_need_otp(self) -> None:
        build_v1_salesforce_session_response(otp=False).require_otp_verified()

    def test_error_is_forbidden(self) -> None:
        assert OTPNotVerifiedError.status_code == 403


@pytest.mark.unit
class TestMerchantSessionServiceRequiresOtp:
    def test_update_session_merchant(self) -> None:
        service, session_service, lambda_service = _merchant_session_service(
            _unverified_session()
        )

        with pytest.raises(OTPNotVerifiedError):
            service.update_session_merchant(uuid4(), _merchant_request())

        session_service.update_session.assert_not_called()
        lambda_service.invoke_lambda_function_async.assert_not_called()

    def test_update_session_merchant_id(self) -> None:
        service, session_service, _ = _merchant_session_service(_unverified_session())

        with pytest.raises(OTPNotVerifiedError):
            service.update_session_merchant_id(
                uuid4(),
                UpdateSessionMerchantIdRequest(
                    merchant_id="RC-1", is_new_business=False
                ),
            )

        session_service.update_session.assert_not_called()

    def test_get_merchant_data(self) -> None:
        service, _, lambda_service = _merchant_session_service(_unverified_session())

        with pytest.raises(OTPNotVerifiedError):
            service.get_merchant_data(uuid4(), "merchant-1")

        lambda_service.invoke_lambda_function_sync.assert_not_called()

    def test_resolve_opportunity(self) -> None:
        service, _, lambda_service = _merchant_session_service(_unverified_session())

        with pytest.raises(OTPNotVerifiedError):
            service.resolve_opportunity(_unverified_session())

        lambda_service.invoke_lambda_function_async.assert_not_called()


@pytest.mark.unit
class TestSessionServiceRequiresOtp:
    def _service(self, session: SessionResponse) -> tuple[SessionService, MagicMock]:
        lambda_service = MagicMock()
        service = SessionService(MagicMock(), lambda_service, MagicMock())
        service.get_session = MagicMock(return_value=session)  # type: ignore[method-assign]
        return service, lambda_service

    @patch("app.services.sessions.app_secrets")
    def test_evaluate_session(self, _secrets: MagicMock) -> None:
        service, lambda_service = self._service(_unverified_session())

        with pytest.raises(OTPNotVerifiedError):
            service.evaluate_session(uuid4())

        lambda_service.invoke_lambda_function_async.assert_not_called()

    @patch("app.services.sessions.app_secrets")
    def test_evaluate_pending_review_skips_otp_for_salesforce_loopback(
        self, secrets: MagicMock
    ) -> None:
        """SF pending-review loopback re-calls evaluate on the FAAS session after TTL."""
        secrets.environment = "test"
        secrets.databricks_job_id = "job"
        secrets.databricks_job_run_endpoint = "/run"
        session = build_v2_session_response(
            otp=False,
            otp_data=None,
            status=SessionStatus.PENDING_REVIEW.value,
            opportunity_id="006Sm00000lzD6vIAE",
        )
        service, lambda_service = self._service(session)

        result = service.evaluate_session(session.session_id)

        assert result is session
        lambda_service.invoke_lambda_function_async.assert_called_once()

    def test_get_session_offer(self) -> None:
        service, _ = self._service(_unverified_session())

        with pytest.raises(OTPNotVerifiedError):
            service.get_session_offer(uuid4())

    def test_get_session_pre_existing_records(self) -> None:
        service, _ = self._service(_unverified_session())

        with pytest.raises(OTPNotVerifiedError):
            service.get_session_pre_existing_records(uuid4())


@pytest.mark.unit
class TestDocumentsServiceRequiresOtp:
    def test_delete_document(self) -> None:
        session_service = MagicMock()
        session_service.get_session.return_value = _unverified_session()

        with pytest.raises(OTPNotVerifiedError):
            DocumentsService(session_service).delete_document(uuid4(), uuid4())

        session_service.update_session.assert_not_called()

    def test_handle_document_upload(self) -> None:
        session_service = MagicMock()
        session_service.get_session.return_value = _unverified_session()

        with pytest.raises(OTPNotVerifiedError):
            DocumentsService(session_service).handle_document_upload(
                uuid4(),
                CreateDocumentsData(
                    filename="test.pdf",
                    presigned_url="https://s3.example.com/test.pdf",
                    status="submitted",
                ),
            )

        session_service.update_session.assert_not_called()

    def test_handle_document_uploads(self) -> None:
        session_service = MagicMock()
        session_service.get_session.return_value = _unverified_session()

        with pytest.raises(OTPNotVerifiedError):
            DocumentsService(session_service).handle_document_uploads(
                uuid4(),
                [
                    UploadDocumentsRequest(
                        filename="test.pdf",
                        presigned_url="https://s3.example.com/test.pdf",
                        password=None,
                        metadata={},
                        provider_name="spike",
                    )
                ],
            )

        session_service.update_session.assert_not_called()


@pytest.mark.unit
class TestCrmOpportunityRequiresOtp:
    @patch("app.services.merchant.app_secrets")
    def test_process_crm_opportunity(self, _secrets: MagicMock) -> None:
        crm_service = MagicMock()
        service = MerchantService(
            MagicMock(), MagicMock(), MagicMock(), crm_service, MagicMock()
        )

        with pytest.raises(OTPNotVerifiedError):
            service.process_crm_opportunity(
                _unverified_session(), OpportunityStage.BUSINESS_INFO_SUPPLIED
            )

        crm_service.create_opportunity.assert_not_called()
        crm_service.create_mock_opportunity.assert_not_called()

    @patch("app.services.merchant.app_secrets")
    def test_process_crm_opportunity_update(self, _secrets: MagicMock) -> None:
        crm_service = MagicMock()
        service = MerchantService(
            MagicMock(), MagicMock(), MagicMock(), crm_service, MagicMock()
        )
        session = _unverified_session()
        session.opportunity_id = "006Sm00000lzD6vIAE"

        with pytest.raises(OTPNotVerifiedError):
            service.process_crm_opportunity_update(
                session, OpportunityStage.BANK_STATEMENTS_SUBMITTED
            )

        crm_service.update_opportunity.assert_not_called()
        crm_service.update_mock_opportunity.assert_not_called()
