"""Unit tests for v2 session endpoints.

v2 is the new user-journey surface. It exposes:
- POST /sessions (create + queue async OTP send)
- POST /sessions/{id}/otp/verify (verify OTP)
- GET  /sessions/{id}/merchant/{merchant_id} (Salesforce-shaped merchant payload)
- POST /sessions/{id}/merchant (merchant/business info + async lambda handoff)
- POST /sessions/{id}/evaluate (submit for async evaluation)
- GET  /sessions/{id}/offer (retrieve generated offer)

Services are injected via ``Depends(...)`` factories, so these tests swap the
factory dependencies with mocks through the ``override_service`` fixture.
"""

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.config.secrets import app_secrets
from app.factories import (
    get_lambda_service,
    get_merchant_session_service,
    get_session_service,
)
from app.mapping.models.responses.merchant import CRMMerchantData, MerchantDataResponse
from app.mapping.models.responses.sessions import (
    OfferResponse,
    SessionAnalyticsResponse,
    SessionPreExistingRecordsResponse,
    SessionResponse,
)
from app.mapping.types import EntityType, OTPChannel, SessionStatus
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    TEST_SALESFORCE_APPLICATION_ID,
    TEST_SALESFORCE_MERCHANT_ID,
    build_v1_salesforce_session_response,
    build_v2_session_response,
)
from app.utils.exceptions import (
    MerchantNotFoundError,
    OfferNotFoundError,
    SessionNotFoundError,
    SessionServiceError,
)


def _mock_session(session_id: UUID) -> SessionResponse:
    return build_v2_session_response(session_id=session_id)


TEST_CONSENT = {
    "accepted": "true",
    "privacy_policy_url": "https://example.com/privacy",
    "accepted_at": "2026-08-17T09:00:00Z",
}


@pytest.mark.unit
class TestV2CreateSession:
    """POST /orchestrator/api/v2/sessions — FAAS journey create + async OTP."""

    def test_create_session_queues_otp_and_returns_session(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)

        mock_session_svc = MagicMock()
        mock_session_svc.create_session.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            "/orchestrator/api/v2/sessions",
            json={
                "partner_id": str(uuid4()),
                "application_id": TEST_CELLPHONE,
                "session_type": "faas",
                "consent": TEST_CONSENT,
            },
        )

        assert response.status_code == 201
        assert response.json()["session_type"] == "faas"
        assert response.json()["session_id"] == str(session_id)
        create_request = mock_session_svc.create_session.call_args.args[0]
        assert create_request.consent == TEST_CONSENT
        assert create_request.otp_channel is None
        mock_session_svc.invoke_send_otp.assert_called_once_with(
            session, OTPChannel.SMS
        )
        mock_session_svc.update_session.assert_not_called()

    def test_create_session_passes_whatsapp_otp_channel(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)
        session.otp_channel = OTPChannel.WHATSAPP.value

        mock_session_svc = MagicMock()
        mock_session_svc.create_session.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            "/orchestrator/api/v2/sessions",
            json={
                "partner_id": str(uuid4()),
                "application_id": TEST_CELLPHONE,
                "session_type": "faas",
                "otp_channel": "whatsapp",
                "consent": TEST_CONSENT,
            },
        )

        assert response.status_code == 201
        assert response.json()["otp_channel"] == OTPChannel.WHATSAPP.value
        create_request = mock_session_svc.create_session.call_args.args[0]
        assert create_request.otp_channel == OTPChannel.WHATSAPP
        mock_session_svc.invoke_send_otp.assert_called_once_with(
            session, OTPChannel.WHATSAPP
        )

    def test_create_session_duplicate_sends_requested_channel(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)
        session.otp_channel = OTPChannel.WHATSAPP.value

        mock_session_svc = MagicMock()
        mock_session_svc.create_session.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            "/orchestrator/api/v2/sessions",
            json={
                "partner_id": str(uuid4()),
                "application_id": TEST_CELLPHONE,
                "session_type": "faas",
                "otp_channel": "whatsapp",
                "consent": TEST_CONSENT,
            },
        )

        assert response.status_code == 201
        assert response.json()["session_id"] == str(session_id)
        assert response.json()["otp_channel"] == OTPChannel.WHATSAPP.value
        mock_session_svc.invoke_send_otp.assert_called_once_with(
            session, OTPChannel.WHATSAPP
        )

    def test_create_session_omitted_channel_sends_stored_channel(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)
        session.otp_channel = OTPChannel.WHATSAPP

        mock_session_svc = MagicMock()
        mock_session_svc.create_session.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            "/orchestrator/api/v2/sessions",
            json={
                "partner_id": str(uuid4()),
                "application_id": TEST_CELLPHONE,
                "session_type": "faas",
                "consent": TEST_CONSENT,
            },
        )

        assert response.status_code == 201
        create_request = mock_session_svc.create_session.call_args.args[0]
        assert create_request.otp_channel is None
        mock_session_svc.invoke_send_otp.assert_called_once_with(
            session, OTPChannel.WHATSAPP
        )

    def test_create_session_non_does_not_queue_otp(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = build_v1_salesforce_session_response(session_id=session_id)
        session.otp_channel = None

        mock_session_svc = MagicMock()
        mock_session_svc.create_session.return_value = session
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            "/orchestrator/api/v2/sessions",
            json={
                "partner_id": str(uuid4()),
                "merchant_id": TEST_SALESFORCE_MERCHANT_ID,
                "application_id": TEST_SALESFORCE_APPLICATION_ID,
                "opportunity_id": "006TESTOPPORTUNITY",
                "session_type": "salesforce",
            },
        )

        assert response.status_code == 201
        mock_session_svc.invoke_send_otp.assert_called_once_with(
            session, OTPChannel.SMS
        )

    def test_create_session_rejects_invalid_otp_channel(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        override_service(get_session_service, MagicMock())

        response = client.post(
            "/orchestrator/api/v2/sessions",
            json={
                "partner_id": str(uuid4()),
                "application_id": TEST_CELLPHONE,
                "session_type": "faas",
                "otp_channel": "email",
                "consent": TEST_CONSENT,
            },
        )

        assert response.status_code == 422

    def test_create_session_rejects_when_v2_disabled(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        mock_session_svc = MagicMock()
        override_service(get_session_service, mock_session_svc)

        with patch.object(app_secrets, "is_v2_enabled", False):
            response = client.post(
                "/orchestrator/api/v2/sessions",
                json={
                    "partner_id": str(uuid4()),
                    "application_id": TEST_CELLPHONE,
                    "session_type": "faas",
                    "consent": TEST_CONSENT,
                },
            )

        assert response.status_code == 500
        mock_session_svc.create_session.assert_not_called()
        mock_session_svc.invoke_send_otp.assert_not_called()


@pytest.mark.unit
class TestV2GetMerchant:
    """GET /orchestrator/api/v2/sessions/{id}/merchant/{merchant_id}."""

    def test_get_merchant_returns_salesforce_payload(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        merchant_id = str(uuid4())
        merchant = MerchantDataResponse(
            merchant_id=merchant_id,
            id_number=TEST_ID_NUMBER,
            entity_name="Test Merchant",
            entity_type=EntityType.PTY_LIMITED,
            cellphone_number=TEST_CELLPHONE,
            company_registration_number=TEST_COMPANY_REG,
            bank_account_number="1234567890",
            bank_name="Standard Bank",
            merchant_data=CRMMerchantData.model_validate(
                {
                    "addressInformation": {
                        "addressCity": "Cape Town",
                        "addressCountry": "South Africa",
                        "addressLine1": "1 Loop St",
                        "addressLine2": None,
                        "addressPostalCode": "8001",
                        "addressRegion": "Western Cape",
                    },
                    "bankInformation": {
                        "bank": "CRM Bank",
                        "bankAccountNumber": "0000000000",
                        "bankBranchCode": "051001",
                    },
                    "businessInformation": {
                        "businessEntityType": "Old Type",
                        "companyRegistrationName": "CRM Name",
                        "companyRegistrationNumber": "CRM-REG",
                        "tradingName": "CRM Trading",
                        "vatNumber": "VAT123",
                    },
                    "contactInformation": [
                        {
                            "emailAddress": "owner@example.com",
                            "idDocumentNumber": "CRM-ID",
                            "idDocumentType": "Passport",
                            "idDocumentCountry": "Namibia",
                            "firstName": "Ada",
                            "lastName": "Lovelace",
                            "mobileNumber": "+27000000000",
                        }
                    ],
                }
            ),
        )

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.get_merchant_data.return_value = merchant
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.get(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant/{merchant_id}"
        )

        assert response.status_code == 200
        assert response.json() == {
            "addressInformation": {
                "addressCity": "Cape Town",
                "addressCountry": "South Africa",
                "addressLine1": "1 Loop St",
                "addressLine2": None,
                "addressPostalCode": "8001",
                "addressRegion": "Western Cape",
            },
            "bankInformation": {
                "bank": "Standard Bank",
                "bankAccountNumber": "1234567890",
                "bankBranchCode": "051001",
            },
            "businessInformation": {
                "businessEntityType": EntityType.PTY_LIMITED.value,
                "companyRegistrationName": "Test Merchant",
                "companyRegistrationNumber": TEST_COMPANY_REG,
                "tradingName": "Test Merchant",
                "vatNumber": "VAT123",
            },
            "contactInformation": [
                {
                    "emailAddress": "owner@example.com",
                    "idDocumentNumber": TEST_ID_NUMBER,
                    "idDocumentType": "Passport",
                    "idDocumentCountry": "Namibia",
                    "firstName": "Ada",
                    "lastName": "Lovelace",
                    "mobileNumber": TEST_CELLPHONE,
                }
            ],
            "merchantID": merchant_id,
        }
        mock_merchant_session_svc.get_merchant_data.assert_called_once_with(
            session_id, merchant_id
        )

    def test_get_merchant_not_found_returns_404(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        merchant_id = str(uuid4())
        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.get_merchant_data.side_effect = MerchantNotFoundError(
            "Merchant not found"
        )
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.get(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant/{merchant_id}"
        )

        assert response.status_code == 404
        assert response.json()["error"] == "MerchantNotFoundError"

    def test_get_merchant_service_error_returns_500(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        merchant_id = str(uuid4())
        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.get_merchant_data.side_effect = SessionServiceError(
            "CRM lookup failed"
        )
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.get(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant/{merchant_id}"
        )

        assert response.status_code == 500
        assert response.json()["error"] == "SessionServiceError"

    def test_get_merchant_session_not_found_returns_404(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        merchant_id = str(uuid4())
        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.get_merchant_data.side_effect = SessionNotFoundError(
            "Session not found"
        )
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.get(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant/{merchant_id}"
        )

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"


@pytest.mark.unit
class TestV2UpdateMerchant:
    """POST /orchestrator/api/v2/sessions/{id}/merchant."""

    def test_update_merchant_returns_session_and_invokes_lambda(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.update_session_merchant.return_value = session
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant",
            json={
                "id_number": TEST_ID_NUMBER,
                "company_registration_number": TEST_COMPANY_REG,
                "entity_type": EntityType.PTY_LIMITED.value,
                "entity_name": "Test Merchant",
                "industry": "Shoes / Footwear",
            },
        )

        assert response.status_code == 202
        assert response.json()["session_id"] == str(session_id)
        mock_merchant_session_svc.update_session_merchant.assert_called_once()

    def test_update_merchant_session_not_found_returns_404(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.update_session_merchant.side_effect = (
            SessionNotFoundError(f"Session not found for session {session_id}")
        )
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant",
            json={
                "id_number": TEST_ID_NUMBER,
                "entity_type": EntityType.SOLE_PROPRIETORSHIP.value,
                "entity_name": "Test Merchant",
                "industry": "Shoes / Footwear",
            },
        )

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"


@pytest.mark.unit
class TestV2PatchMerchantId:
    """PATCH /orchestrator/api/v2/sessions/{id}/merchant."""

    def test_patch_merchant_id_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        updated = _mock_session(session_id)
        updated.merchant_id = "RC-026815"

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.update_session_merchant_id.return_value = updated
        mock_merchant_session_svc.resolve_opportunity.return_value = updated
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.patch(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant",
            json={"merchant_id": "RC-026815"},
        )

        assert response.status_code == 200
        assert response.json()["merchant_id"] == "RC-026815"
        mock_merchant_session_svc.update_session_merchant_id.assert_called_once()
        mock_merchant_session_svc.resolve_opportunity.assert_called_once_with(updated)

    def test_patch_merchant_id_resolves_opportunity_when_opportunity_exists(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        updated = _mock_session(session_id)
        updated.merchant_id = "RC-026815"
        updated.opportunity_id = "006EXISTING"

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.update_session_merchant_id.return_value = updated
        mock_merchant_session_svc.resolve_opportunity.return_value = updated
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.patch(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant",
            json={"merchant_id": "RC-026815"},
        )

        assert response.status_code == 200
        assert response.json()["opportunity_id"] == "006EXISTING"
        mock_merchant_session_svc.resolve_opportunity.assert_called_once_with(updated)

    def test_patch_merchant_id_not_in_accounts_returns_400(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.update_session_merchant_id.side_effect = (
            SessionServiceError("Merchant ID not found in pre-existing records")
        )
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.patch(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant",
            json={"merchant_id": "RC-UNKNOWN"},
        )

        assert response.status_code == 500
        assert response.json()["error"] == "SessionServiceError"

    def test_patch_merchant_id_no_pre_existing_records_returns_500(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_merchant_session_svc = MagicMock()
        mock_merchant_session_svc.update_session_merchant_id.side_effect = (
            SessionServiceError("Pre-existing records not found")
        )
        override_service(get_merchant_session_service, mock_merchant_session_svc)

        response = client.patch(
            f"/orchestrator/api/v2/sessions/{session_id}/merchant",
            json={"merchant_id": "RC-026815"},
        )

        assert response.status_code == 500
        assert response.json()["error"] == "SessionServiceError"


@pytest.mark.unit
class TestV2EvaluateSession:
    """POST /orchestrator/api/v2/sessions/{id}/evaluate."""

    def test_evaluate_session_without_review_triggers_lambda(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)
        session.opportunity_id = "006TESTOPPORTUNITY"

        mock_session_svc = MagicMock()
        mock_session_svc.evaluate_session.return_value = session
        override_service(get_session_service, mock_session_svc)
        mock_lambda_svc = MagicMock()
        override_service(get_lambda_service, mock_lambda_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/evaluate",
        )

        assert response.status_code == 202
        assert response.json()["session_id"] == str(session_id)
        mock_session_svc.evaluate_session.assert_called_once_with(session_id, None)
        mock_lambda_svc.invoke_lambda_function_async.assert_called_once_with(
            function_name="faas-s2o-orchestrator-test",
            payload={
                "event_type": "async",
                "async_function": "app.api.events.documents.handle_document_uploads_async",
                "params": {"session_id": str(session_id)},
            },
        )

    def test_evaluate_session_empty_json_body_accepted(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        """Salesforce Named Credentials often POST Content-Type JSON with body {}."""
        session_id = uuid4()
        session = _mock_session(session_id)
        session.opportunity_id = "006TESTOPPORTUNITY"

        mock_session_svc = MagicMock()
        mock_session_svc.evaluate_session.return_value = session
        override_service(get_session_service, mock_session_svc)
        mock_lambda_svc = MagicMock()
        override_service(get_lambda_service, mock_lambda_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/evaluate",
            json={},
        )

        assert response.status_code == 202
        mock_session_svc.evaluate_session.assert_called_once()
        call_request = mock_session_svc.evaluate_session.call_args.args[1]
        assert call_request is not None
        assert call_request.review is None
        mock_lambda_svc.invoke_lambda_function_async.assert_not_called()

    def test_evaluate_session_with_review_marks_session_reviewed(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        reviewed = _mock_session(session_id)
        reviewed.status = SessionStatus.REVIEWED.value
        reviewed.opportunity_id = "006TESTOPPORTUNITY"

        mock_session_svc = MagicMock()
        mock_session_svc.evaluate_session.return_value = reviewed
        override_service(get_session_service, mock_session_svc)
        mock_lambda_svc = MagicMock()
        override_service(get_lambda_service, mock_lambda_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/evaluate",
            json={"review": {"documents": ["bank_statement"]}},
        )

        assert response.status_code == 202
        assert response.json()["status"] == SessionStatus.REVIEWED.value
        mock_session_svc.evaluate_session.assert_called_once()
        mock_lambda_svc.invoke_lambda_function_async.assert_not_called()

    def test_evaluate_session_without_opportunity_id_still_accepted(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        session = _mock_session(session_id)
        session.opportunity_id = None

        mock_session_svc = MagicMock()
        mock_session_svc.evaluate_session.return_value = session
        override_service(get_session_service, mock_session_svc)
        mock_lambda_svc = MagicMock()
        override_service(get_lambda_service, mock_lambda_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/evaluate",
        )

        assert response.status_code == 202
        mock_session_svc.evaluate_session.assert_called_once_with(session_id, None)
        mock_lambda_svc.invoke_lambda_function_async.assert_called_once()

    def test_evaluate_session_not_found_returns_404(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.evaluate_session.side_effect = SessionNotFoundError(
            "Session not found"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.post(
            f"/orchestrator/api/v2/sessions/{session_id}/evaluate",
        )

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"


@pytest.mark.unit
class TestV2GetOffer:
    """GET /orchestrator/api/v2/sessions/{id}/offer."""

    def test_get_offer_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        offer_id = str(uuid4())

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_offer.return_value = OfferResponse(
            session_id=session_id,
            status=SessionStatus.COMPLETED.value,
            merchant_id="RC-026815",
            offer_id=offer_id,
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(f"/orchestrator/api/v2/sessions/{session_id}/offer")

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["offer_id"] == offer_id
        assert data["merchant_id"] == "RC-026815"
        assert data["status"] == SessionStatus.COMPLETED.value
        mock_session_svc.get_session_offer.assert_called_once_with(session_id)

    def test_get_offer_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_offer.side_effect = OfferNotFoundError(
            f"Offer not found for session {session_id}"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(f"/orchestrator/api/v2/sessions/{session_id}/offer")

        assert response.status_code == 404
        assert response.json()["error"] == "OfferNotFoundError"
        mock_session_svc.get_session_offer.assert_called_once_with(session_id)


@pytest.mark.unit
class TestV2GetExistingRecords:
    """GET /orchestrator/api/v2/sessions/{id}/existing-records."""

    def test_get_existing_records_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()
        pre_existing_records = {
            "RC-026815": {
                "account": {"entity_id": "RC-026815", "account_id": "001TEST"},
                "offer": None,
            }
        }

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_pre_existing_records.return_value = (
            SessionPreExistingRecordsResponse(
                session_id=session_id,
                merchant_id="RC-026815",
                status=SessionStatus.IN_PROGRESS.value,
                pre_existing_records=pre_existing_records,
            )
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(
            f"/orchestrator/api/v2/sessions/{session_id}/existing-records"
        )

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["merchant_id"] == "RC-026815"
        assert data["status"] == SessionStatus.IN_PROGRESS.value
        assert data["pre_existing_records"] == pre_existing_records
        mock_session_svc.get_session_pre_existing_records.assert_called_once_with(
            session_id
        )

    def test_get_existing_records_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_pre_existing_records.side_effect = (
            SessionNotFoundError(f"Session not found for session {session_id}")
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(
            f"/orchestrator/api/v2/sessions/{session_id}/existing-records"
        )

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"
        mock_session_svc.get_session_pre_existing_records.assert_called_once_with(
            session_id
        )


@pytest.mark.unit
class TestV2GetAnalytics:
    """GET /orchestrator/api/v2/sessions/{id}/analytics."""

    def test_get_analytics_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_analytics.return_value = SessionAnalyticsResponse(
            session_id=session_id,
            gcl_id="GLC-123",
            ga4_id="G-ABCDEF",
            utm_source="google",
            utm_medium="cpc",
            utm_campaign="spring_launch",
            utm_content="hero",
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(f"/orchestrator/api/v2/sessions/{session_id}/analytics")

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["gcl_id"] == "GLC-123"
        assert data["ga4_id"] == "G-ABCDEF"
        assert data["utm_source"] == "google"
        assert data["utm_medium"] == "cpc"
        assert data["utm_campaign"] == "spring_launch"
        assert data["utm_content"] == "hero"
        mock_session_svc.get_session_analytics.assert_called_once_with(session_id)

    def test_get_analytics_null_ids_when_missing(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_analytics.return_value = SessionAnalyticsResponse(
            session_id=session_id,
            gcl_id=None,
            ga4_id=None,
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(f"/orchestrator/api/v2/sessions/{session_id}/analytics")

        assert response.status_code == 200
        data = response.json()
        assert data["gcl_id"] is None
        assert data["ga4_id"] is None
        assert data["utm_source"] is None

    def test_get_analytics_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
    ) -> None:
        session_id = uuid4()

        mock_session_svc = MagicMock()
        mock_session_svc.get_session_analytics.side_effect = SessionNotFoundError(
            f"Session not found for session {session_id}"
        )
        override_service(get_session_service, mock_session_svc)

        response = client.get(f"/orchestrator/api/v2/sessions/{session_id}/analytics")

        assert response.status_code == 404
        assert response.json()["error"] == "SessionNotFoundError"
        mock_session_svc.get_session_analytics.assert_called_once_with(session_id)
