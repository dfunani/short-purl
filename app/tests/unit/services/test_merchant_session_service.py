"""Unit tests for MerchantSessionService."""

from typing import Any
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.mapping.models.requests.sessions import (
    UpdateSessionMerchantIdRequest,
    UpdateSessionMerchantRequest,
)
from app.mapping.types import BureauEntityType, EntityType, SessionStatus
from app.services.merchant_session import MerchantSessionService
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    build_v2_session_response,
)
from app.utils.exceptions import SessionServiceError
from app.utils.merchants import derive_merchant_id


def _crm_merchant_payload() -> dict[str, Any]:
    return {
        "addressInformation": {
            "addressCity": "Johannesburg",
            "addressCountry": "South Africa",
            "addressLine1": "10 Main Rd",
            "addressLine2": None,
            "addressPostalCode": "2000",
            "addressRegion": "Gauteng",
        },
        "bankInformation": {
            "bank": None,
            "bankAccountNumber": None,
            "bankBranchCode": "051001",
        },
        "businessInformation": {
            "businessEntityType": None,
            "companyRegistrationName": None,
            "companyRegistrationNumber": None,
            "tradingName": None,
            "vatNumber": "4123456789",
        },
        "contactInformation": [
            {
                "emailAddress": "merchant@example.com",
                "idDocumentNumber": None,
                "idDocumentType": None,
                "idDocumentCountry": None,
                "firstName": "Jane",
                "lastName": "Doe",
                "mobileNumber": None,
            }
        ],
    }


def _service_with_crm_lookup(
    session: Any,
    crm_payload: dict[str, Any] | None = None,
) -> tuple[MerchantSessionService, MagicMock, MagicMock]:
    mock_session_svc = MagicMock()
    mock_session_svc.get_session.return_value = session
    mock_lambda_svc = MagicMock()
    mock_lambda_svc.invoke_lambda_function_sync.return_value = (
        crm_payload or _crm_merchant_payload()
    )
    return (
        MerchantSessionService(mock_session_svc, mock_lambda_svc),
        mock_session_svc,
        mock_lambda_svc,
    )


@pytest.mark.unit
class TestMerchantSessionService:
    @patch("app.services.merchant_session.app_secrets")
    def test_update_session_merchant_stores_payload_and_invokes_webhook(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        session.application_id = TEST_CELLPHONE
        merchant_uuid = derive_merchant_id(
            TEST_CELLPHONE, TEST_ID_NUMBER, TEST_COMPANY_REG
        )

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session
        mock_lambda_svc = MagicMock()
        service = MerchantSessionService(mock_session_svc, mock_lambda_svc)

        request = UpdateSessionMerchantRequest(
            id_number=TEST_ID_NUMBER,
            company_registration_number=TEST_COMPANY_REG,
            entity_type=EntityType.PTY_LIMITED,
            entity_name="Test Merchant",
            industry="Shoes / Footwear",
        )
        result = service.update_session_merchant(session_id, request)

        assert result == session
        mock_session_svc.update_session.assert_called_once_with(
            session_id,
            merchant={
                "id_number": TEST_ID_NUMBER,
                "company_registration_number": TEST_COMPANY_REG,
                "entity_type": EntityType.PTY_LIMITED.value,
                "entity_name": "Test Merchant",
                "industry_group": None,
                "industry": "Shoes / Footwear",
                "bureau_entity_type": BureauEntityType.COMPANY.value,
                "cellphone_number": TEST_CELLPHONE,
            },
            status=SessionStatus.VERIFYING.value,
            merchant_id=merchant_uuid,
        )
        mock_lambda_svc.invoke_lambda_function_async.assert_called_once_with(
            function_name="faas-s2o-orchestrator-test",
            payload={
                "event_type": "async",
                "async_function": "app.api.events.sessions.handle_session_merchant_webhook",
                "params": {"session_id": str(session_id)},
            },
        )

    @patch("app.services.merchant_session.app_secrets")
    def test_update_session_merchant_stores_industry_with_payload(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        session.application_id = TEST_CELLPHONE
        merchant_uuid = derive_merchant_id(
            TEST_CELLPHONE, TEST_ID_NUMBER, TEST_COMPANY_REG
        )

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        request = UpdateSessionMerchantRequest(
            id_number=TEST_ID_NUMBER,
            company_registration_number=TEST_COMPANY_REG,
            entity_type=EntityType.PTY_LIMITED,
            entity_name="Test Merchant",
            industry_group="Clothing / Textiles / Footwear",
            industry="Shoes / Footwear",
        )
        service.update_session_merchant(session_id, request)

        mock_session_svc.update_session.assert_called_once_with(
            session_id,
            merchant={
                "id_number": TEST_ID_NUMBER,
                "company_registration_number": TEST_COMPANY_REG,
                "entity_type": EntityType.PTY_LIMITED.value,
                "entity_name": "Test Merchant",
                "industry_group": "Clothing / Textiles / Footwear",
                "industry": "Shoes / Footwear",
                "bureau_entity_type": BureauEntityType.COMPANY.value,
                "cellphone_number": TEST_CELLPHONE,
            },
            status=SessionStatus.VERIFYING.value,
            merchant_id=merchant_uuid,
        )

    def test_update_session_merchant_id_same_merchant_early_return(self) -> None:
        session_id = uuid4()
        session = build_v2_session_response(
            session_id=session_id, merchant_id="RC-026815"
        )

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        result = service.update_session_merchant_id(
            session_id,
            UpdateSessionMerchantIdRequest(merchant_id="RC-026815"),
        )

        assert result == session
        mock_session_svc.update_session.assert_not_called()

    @pytest.mark.parametrize("pre_existing_records", [None, {}])
    def test_update_session_merchant_id_missing_pre_existing_records(
        self, pre_existing_records: dict[str, Any] | None
    ) -> None:
        session_id = uuid4()
        session = build_v2_session_response(
            session_id=session_id, merchant_id="RC-OTHER"
        )
        session.pre_existing_records = pre_existing_records

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        with pytest.raises(SessionServiceError, match="Pre-existing records not found"):
            service.update_session_merchant_id(
                session_id,
                UpdateSessionMerchantIdRequest(merchant_id="RC-026815"),
            )

    def test_update_session_merchant_id_success(self) -> None:
        session_id = uuid4()
        session = build_v2_session_response(
            session_id=session_id, merchant_id="RC-OTHER"
        )
        session.pre_existing_records = {"RC-026815": {"account": {}, "offer": None}}

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        result = service.update_session_merchant_id(
            session_id,
            UpdateSessionMerchantIdRequest(merchant_id="RC-026815"),
        )

        assert result == session
        mock_session_svc.update_session.assert_called_once_with(
            session_id, merchant_id="RC-026815"
        )

    def test_update_session_merchant_id_rejects_unknown_merchant(self) -> None:
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        session.pre_existing_records = {"RC-026815": {"account": {}, "offer": None}}

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        with pytest.raises(
            SessionServiceError, match="not found in pre-existing records"
        ):
            service.update_session_merchant_id(
                session_id,
                UpdateSessionMerchantIdRequest(merchant_id="RC-UNKNOWN"),
            )

    def test_update_session_merchant_id_new_business_derives_merchant_id(self) -> None:
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id, merchant_id="RC-OLD")
        session.application_id = TEST_CELLPHONE
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "company_registration_number": TEST_COMPANY_REG,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "New Business",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        expected_merchant_id = derive_merchant_id(
            TEST_CELLPHONE, TEST_ID_NUMBER, TEST_COMPANY_REG
        )

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        result = service.update_session_merchant_id(
            session_id,
            UpdateSessionMerchantIdRequest(
                merchant_id="RC-IGNORED", is_new_business=True
            ),
        )

        assert result == session
        mock_session_svc.update_session.assert_called_once_with(
            session_id,
            merchant_id=expected_merchant_id,
        )

    def test_update_session_merchant_id_new_business_without_merchant_falls_through(
        self,
    ) -> None:
        session_id = uuid4()
        session = build_v2_session_response(
            session_id=session_id, merchant_id="RC-OTHER"
        )
        session.merchant = None
        session.pre_existing_records = {"RC-026815": {"account": {}, "offer": None}}

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session
        service = MerchantSessionService(mock_session_svc, MagicMock())

        result = service.update_session_merchant_id(
            session_id,
            UpdateSessionMerchantIdRequest(
                merchant_id="RC-026815", is_new_business=True
            ),
        )

        assert result == session
        mock_session_svc.update_session.assert_called_once_with(
            session_id, merchant_id="RC-026815"
        )

    @patch("app.services.merchant_session.app_secrets")
    def test_resolve_opportunity_uses_nested_account_id(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session_id = uuid4()
        session = build_v2_session_response(session_id=session_id)
        session.opportunity_id = None
        session.merchant_id = "RC-026815"
        session.pre_existing_records = {
            "RC-026815": {
                "account": {
                    "entity_id": "RC-026815",
                    "entity_name": "Test Co",
                    "account_id": "001ABC",
                },
                "offer": None,
            }
        }

        mock_lambda_svc = MagicMock()
        service = MerchantSessionService(MagicMock(), mock_lambda_svc)

        service.resolve_opportunity(session)

        mock_lambda_svc.invoke_lambda_function_async.assert_called_once()
        payload = mock_lambda_svc.invoke_lambda_function_async.call_args.kwargs[
            "payload"
        ]
        assert payload["params"]["account_id"] == "001ABC"
        assert payload["async_function"] == "app.api.events.sessions.handle_crm_call"

    @patch("app.services.merchant_session.app_secrets")
    def test_resolve_opportunity_invokes_crm_even_without_account_id(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session = build_v2_session_response()
        session.merchant_id = "derived-uuid"
        session.pre_existing_records = {}
        mock_lambda_svc = MagicMock()
        service = MerchantSessionService(MagicMock(), mock_lambda_svc)

        service.resolve_opportunity(session)

        payload = mock_lambda_svc.invoke_lambda_function_async.call_args.kwargs[
            "payload"
        ]
        assert payload["params"]["account_id"] is None
        assert payload["async_function"] == "app.api.events.sessions.handle_crm_call"


@pytest.mark.unit
class TestGetMerchantData:
    @patch("app.services.merchant_session.app_secrets")
    def test_get_merchant_data_merges_bank_details_from_nested_decision(
        self, mock_secrets: MagicMock
    ) -> None:
        """Webhook persists DatabricksDecision.model_dump() — bank_details are nested."""
        mock_secrets.environment = "test"
        session_id = uuid4()
        merchant_id = str(uuid4())
        session = build_v2_session_response(session_id=session_id)
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "company_registration_number": TEST_COMPANY_REG,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Test Merchant",
            "entity_type": EntityType.PTY_LIMITED.value,
            "industry": "Shoes / Footwear",
        }
        session.decision = {
            "outcome": "EXCLUDED",
            "decision_id": str(uuid4()),
            "decision": {
                "decision": "EXCLUDE",
                "offer_id": str(uuid4()),
                "bank_details": [
                    {"bank_name": "CAP", "bank_account_number": "2463542612"},
                ],
                "offer_category": "Ineligible",
            },
        }

        service, _, mock_lambda_svc = _service_with_crm_lookup(session)
        result = service.get_merchant_data(session_id, merchant_id)

        assert result.merchant_id == merchant_id
        assert result.id_number == TEST_ID_NUMBER
        assert result.entity_name == "Test Merchant"
        assert result.entity_type == EntityType.PTY_LIMITED
        assert result.cellphone_number == TEST_CELLPHONE
        assert result.company_registration_number == TEST_COMPANY_REG
        assert result.bank_name == "CAP"
        assert result.bank_account_number == "2463542612"
        assert result.merchant_data.contact_information[0]["firstName"] == "Jane"
        assert "bank_name" not in session.merchant
        mock_lambda_svc.invoke_lambda_function_sync.assert_called_once_with(
            function_name="faas-crm-test",
            payload={
                "event_type": "sync",
                "sync_function": "app.utils.async.merchants.get_merchant_data",
                "params": {"merchant_id": merchant_id, "session_id": str(session_id)},
            },
        )
        payload = result.to_dict()
        assert payload["bankInformation"]["bank"] == "Capitec"
        assert payload["bankInformation"]["bankAccountNumber"] == "2463542612"
        assert payload["bankInformation"]["bankBranchCode"] == "051001"
        assert payload["businessInformation"]["vatNumber"] == "4123456789"
        assert (
            payload["contactInformation"][0]["emailAddress"] == "merchant@example.com"
        )
        assert payload["contactInformation"][0]["idDocumentNumber"] == TEST_ID_NUMBER

    @patch("app.services.merchant_session.app_secrets")
    def test_get_merchant_data_merges_bank_details_from_top_level_list(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session_id = uuid4()
        merchant_id = str(uuid4())
        session = build_v2_session_response(session_id=session_id)
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "company_registration_number": TEST_COMPANY_REG,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Test Merchant",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        session.decision = {
            "bank_details": [
                {"bank_name": "Standard Bank", "bank_account_number": "1234567890"},
            ]
        }

        service, _, _ = _service_with_crm_lookup(session)
        result = service.get_merchant_data(session_id, merchant_id)

        assert result.bank_name == "Standard Bank"
        assert result.bank_account_number == "1234567890"

    @patch("app.services.merchant_session.app_secrets")
    def test_get_merchant_data_accepts_bank_details_dict(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session_id = uuid4()
        merchant_id = str(uuid4())
        session = build_v2_session_response(session_id=session_id)
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Sole Trader",
            "entity_type": EntityType.SOLE_PROPRIETORSHIP.value,
        }
        session.decision = {
            "bank_details": {
                "bank_name": "TymeBank",
                "bank_account_number": "9876543210",
            }
        }

        service, _, _ = _service_with_crm_lookup(session)
        result = service.get_merchant_data(session_id, merchant_id)

        assert result.merchant_id == merchant_id
        assert result.bank_name == "TymeBank"
        assert result.bank_account_number == "9876543210"
        assert result.company_registration_number is None

    @patch("app.services.merchant_session.app_secrets")
    def test_get_merchant_data_without_session_merchant_uses_crm(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session = build_v2_session_response()
        session.merchant = None
        session.decision = None
        service, _, mock_lambda_svc = _service_with_crm_lookup(session)

        result = service.get_merchant_data(session.session_id, "merchant-1")

        assert result.merchant_id == "merchant-1"
        assert result.entity_name is None
        assert result.id_number is None
        assert result.bank_name is None
        assert result.merchant_data.contact_information[0]["firstName"] == "Jane"
        payload = result.to_dict()
        assert payload["merchantID"] == "merchant-1"
        assert (
            payload["contactInformation"][0]["emailAddress"] == "merchant@example.com"
        )
        assert payload["businessInformation"]["vatNumber"] == "4123456789"
        mock_lambda_svc.invoke_lambda_function_sync.assert_called_once()

    @patch("app.services.merchant_session.app_secrets")
    def test_get_merchant_data_without_decision_still_resolves(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.environment = "test"
        session = build_v2_session_response()
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Test Merchant",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        session.decision = None
        service, _, _ = _service_with_crm_lookup(session)

        result = service.get_merchant_data(session.session_id, "merchant-1")

        assert result.merchant_id == "merchant-1"
        assert result.entity_name == "Test Merchant"
        assert result.id_number == TEST_ID_NUMBER
        assert result.bank_name is None
        assert result.bank_account_number is None
        payload = result.to_dict()
        assert payload["contactInformation"][0]["idDocumentNumber"] == TEST_ID_NUMBER
        assert payload["bankInformation"]["bankAccountNumber"] is None

    @pytest.mark.parametrize(
        "decision",
        [
            {"bank_details": None},
            {"bank_details": []},
            {"bank_details": ["not-a-dict"]},
            {"bank_details": "not-a-structure"},
            {"status": "completed"},
            {"outcome": "EXCLUDED", "decision": {"offer_id": "x"}},
            {"outcome": "EXCLUDED", "decision": {"bank_details": []}},
            {"outcome": "EXCLUDED", "decision": {"bank_details": "bad"}},
        ],
    )
    @patch("app.services.merchant_session.app_secrets")
    def test_get_merchant_data_missing_bank_details_defaults_to_none(
        self, mock_secrets: MagicMock, decision: dict[str, Any]
    ) -> None:
        mock_secrets.environment = "test"
        session = build_v2_session_response()
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Test Merchant",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        session.decision = decision
        service, _, _ = _service_with_crm_lookup(session)

        result = service.get_merchant_data(session.session_id, "merchant-1")

        assert result.merchant_id == "merchant-1"
        assert result.bank_name is None
        assert result.bank_account_number is None
        payload = result.to_dict()
        assert payload["bankInformation"]["bank"] is None
        assert payload["bankInformation"]["bankAccountNumber"] is None
        assert payload["bankInformation"]["bankBranchCode"] == "051001"

    def test_resolve_bank_details_nested_dict(self) -> None:
        detail = MerchantSessionService._resolve_bank_details(
            {
                "outcome": "EXCLUDED",
                "decision": {
                    "bank_details": {
                        "bank_name": "CAP",
                        "bank_account_number": "2463542612",
                    },
                },
            }
        )
        assert detail == {"bank_name": "CAP", "bank_account_number": "2463542612"}
