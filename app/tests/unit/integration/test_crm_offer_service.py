"""Unit tests for CRM and Offer integration stubs."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.integration.crm import CRMService
from app.integration.offer import OfferService
from app.mapping.models.requests.sessions import CreateOpportunityRequest, UpdateOpportunityRequest
from app.mapping.models.responses.crm import CRMOpportunityUpdateResponse
from app.mapping.models.responses.merchant import MerchantData
from app.mapping.models.responses.pre_existing import (
    PreExistingAccount,
    PreExistingOffer,
)
from app.mapping.types import EntityType
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    build_test_session_response,
)
from app.utils.exceptions import CRMError, OfferNotFoundError, OrchestratorServiceError


def _sample_merchant() -> MerchantData:
    return MerchantData(
        id_number=TEST_ID_NUMBER,
        company_registration_number=TEST_COMPANY_REG,
        cellphone_number=TEST_CELLPHONE,
        entity_name="Example Co",
        entity_type=EntityType.PTY_LIMITED,
        industry_group="Clothing / Textiles / Footwear",
        industry="Shoes / Footwear",
    )


def _opportunity_response_body() -> dict:
    return {
        "account": {"id": "001ABCDEFGHIJKLMN", "status": "created"},
        "opportunity": {"id": "006ABCDEFGHIJKLMN", "status": "created"},
        "contact": {"id": "007ABCDEFGHIJKLMN", "status": "created"},
        "case": {"id": "008ABCDEFGHIJKLMN", "status": "created"},
    }


@pytest.mark.unit
class TestCRMService:
    def test_update_mock_opportunity_returns_salesforce_shaped_ids(self) -> None:
        mock_lambda = MagicMock()
        service = CRMService(mock_lambda)

        result = service.update_mock_opportunity()

        assert result.opportunity.id.startswith("006")
        assert result.case.id.startswith("008")
        assert len(result.opportunity.id) == len(result.case.id) == 18
        assert result.opportunity.status == result.case.status == "updated"
        mock_lambda.invoke_lambda_function_sync.assert_not_called()

    def test_update_mock_opportunity_omits_case_when_requested(self) -> None:
        service = CRMService(MagicMock())

        result = service.update_mock_opportunity(include_case=False)

        assert result.opportunity.id.startswith("006")
        assert result.case is None

    def test_create_mock_opportunity_returns_salesforce_shaped_ids(self) -> None:
        mock_lambda = MagicMock()
        service = CRMService(mock_lambda)

        result = service.create_mock_opportunity()

        assert result.account.id.startswith("001")
        assert result.opportunity.id.startswith("006")
        assert result.contact.id.startswith("007")
        assert result.case.id.startswith("008")
        assert len(result.account.id) == len(result.opportunity.id) == 18
        assert result.account.status == result.opportunity.status == "created"
        mock_lambda.invoke_lambda_function_sync.assert_not_called()

    def test_get_existing_accounts_returns_empty_dict(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {"body": {}, "statusCode": 200}
        service = CRMService(mock_lambda)
        assert service.get_existing_accounts(TEST_CELLPHONE, TEST_ID_NUMBER) == {}

    def test_get_existing_accounts_includes_company_registration(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "body": {
                "RC-1": {
                    "entity_id": "RC-1",
                    "entity_name": "Example Co",
                    "account_id": "001TESTACCOUNTID",
                }
            },
            "statusCode": 200,
        }
        service = CRMService(mock_lambda)

        accounts = service.get_existing_accounts(
            TEST_CELLPHONE,
            TEST_ID_NUMBER,
            TEST_COMPANY_REG,
        )

        assert accounts == {
            "RC-1": PreExistingAccount(
                entity_id="RC-1",
                entity_name="Example Co",
                account_id="001TESTACCOUNTID",
            ),
        }
        payload = mock_lambda.invoke_lambda_function_sync.call_args.kwargs["payload"]
        assert payload["params"]["company_registration_number"] == TEST_COMPANY_REG

    @patch("app.integration.crm.app_secrets")
    def test_get_existing_accounts_non_200_raises_crm_error(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 500,
            "body": {"error": "lookup failed"},
        }
        service = CRMService(mock_lambda)

        with pytest.raises(CRMError, match="Failed to lookup existing accounts"):
            service.get_existing_accounts(TEST_CELLPHONE, TEST_ID_NUMBER)

    @patch("app.integration.crm.app_secrets")
    def test_create_opportunity_success(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 200,
            "body": _opportunity_response_body(),
        }
        service = CRMService(mock_lambda)
        partner_id = uuid4()
        merchant = _sample_merchant()

        merchant_id = "RC-026815"
        opportunity_data = {"StageName": "Business Info Supplied"}
        case_data: dict = {}
        analytics = {"gcl_id": "gcl-1", "ga4_id": "ga4-1"}
        request = CreateOpportunityRequest(
            merchant_data=merchant,
            opportunity_data=opportunity_data,
            case_data=case_data,
            analytics=analytics,
        )
        result = service.create_opportunity(partner_id, merchant_id, request)

        assert result.account.id == "001ABCDEFGHIJKLMN"
        assert result.opportunity.id == "006ABCDEFGHIJKLMN"
        assert result.account.status == "created"
        call_kwargs = mock_lambda.invoke_lambda_function_sync.call_args.kwargs
        assert call_kwargs["function_name"] == "faas-crm-test"
        payload = call_kwargs["payload"]
        assert payload["event_type"] == "sync"
        assert payload["sync_function"] == service._crm_opportunity_function_name
        assert payload["params"]["partner_id"] == str(partner_id)
        assert payload["params"]["merchant_id"] == merchant_id
        assert payload["params"]["merchant"] == merchant.model_dump(mode="json")
        assert payload["params"]["opportunity"] == opportunity_data
        assert payload["params"]["case"] == case_data
        assert payload["params"]["analytics"] == analytics
        assert "account_id" not in payload["params"]["merchant"]

    @patch("app.integration.crm.app_secrets")
    def test_create_opportunity_with_account_id(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 200,
            "body": _opportunity_response_body(),
        }
        service = CRMService(mock_lambda)
        partner_id = uuid4()
        merchant = _sample_merchant()
        account_id = "001EXISTINGACCOUNT"

        merchant_id = "RC-026815"
        request = CreateOpportunityRequest(
            merchant_data=merchant,
            opportunity_data={"StageName": "Business Info Supplied"},
            case_data={},
            analytics={},
        )
        result = service.create_opportunity(partner_id, merchant_id, request, account_id=account_id)

        assert result.account.id == "001ABCDEFGHIJKLMN"
        payload = mock_lambda.invoke_lambda_function_sync.call_args.kwargs["payload"]
        assert payload["params"]["merchant_id"] == merchant_id
        assert payload["params"]["merchant"]["account_id"] == account_id

    @patch("app.integration.crm.app_secrets")
    def test_create_opportunity_non_200_raises_crm_error(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 400,
            "body": {"error": "bad request"},
        }
        service = CRMService(mock_lambda)

        with pytest.raises(CRMError, match="Failed to create opportunity"):
            service.create_opportunity(
                uuid4(),
                "RC-026815",
                CreateOpportunityRequest(
                    merchant_data=_sample_merchant(),
                    opportunity_data={"StageName": "Business Info Supplied"},
                    case_data={},
                    analytics={},
                ),
            )

    @patch("app.integration.crm.app_secrets")
    def test_s2o_document_upload_success(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 200,
            "body": {"uploaded": 1},
        }
        service = CRMService(mock_lambda)
        session_id = uuid4()
        opportunity_id = "006TESTOPPORTUNITY"

        result = service.s2o_document_upload("", opportunity_id, session_id)

        assert result == {"uploaded": 1}
        call_kwargs = mock_lambda.invoke_lambda_function_sync.call_args.kwargs
        assert call_kwargs["function_name"] == "faas-crm-test"
        payload = call_kwargs["payload"]
        assert payload["event_type"] == "sync"
        assert payload["sync_function"] == service._crm_cloud_docs_upload_function_name
        assert payload["params"] == {
            "application_id": "",
            "opportunity_id": opportunity_id,
            "session_id": str(session_id),
        }

    @patch("app.integration.crm.app_secrets")
    def test_s2o_document_upload_non_200_raises_crm_error(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 500,
            "body": {"error": "upload failed"},
        }
        service = CRMService(mock_lambda)

        with pytest.raises(CRMError, match="Failed to upload documents"):
            service.s2o_document_upload("", "006TESTOPPORTUNITY", uuid4())

    @patch("app.integration.crm.app_secrets")
    def test_update_opportunity_success(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 200,
            "body": {
                "opportunity": {"id": "006ABCDEFGHIJKLMN", "status": "updated"},
                "case": {"id": "008ABCDEFGHIJKLMN", "status": "updated"},
            },
        }
        service = CRMService(mock_lambda)
        opportunity_data = {"StageName": "Bank Statements Submitted"}
        case_data: dict = {}
        partner_id = uuid4()
        request = UpdateOpportunityRequest(
            opportunity_data=opportunity_data,
            case_data=case_data,
            partner_id=partner_id,
        )

        result = service.update_opportunity(partner_id, "006ABCDEFGHIJKLMN", request)

        assert isinstance(result, CRMOpportunityUpdateResponse)
        assert result.opportunity.id == "006ABCDEFGHIJKLMN"
        assert result.case.id == "008ABCDEFGHIJKLMN"
        assert result.opportunity.status == "updated"
        call_kwargs = mock_lambda.invoke_lambda_function_sync.call_args.kwargs
        assert call_kwargs["function_name"] == "faas-crm-test"
        payload = call_kwargs["payload"]
        assert payload["event_type"] == "sync"
        assert payload["sync_function"] == service._crm_opportunity_update_function_name
        assert payload["params"] == {
            "opportunity_id": "006ABCDEFGHIJKLMN",
            "partner_id": str(partner_id),
            "opportunity": opportunity_data,
            "case": case_data,
        }

    @patch("app.integration.crm.app_secrets")
    def test_update_opportunity_sends_null_case(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 200,
            "body": {
                "opportunity": {"id": "006ABCDEFGHIJKLMN", "status": "updated"},
                "case": None,
            },
        }
        service = CRMService(mock_lambda)
        partner_id = uuid4()
        request = UpdateOpportunityRequest(
            opportunity_data={"StageName": "Bank Statements Submitted"},
            case_data=None,
            partner_id=partner_id,
        )

        result = service.update_opportunity(partner_id, "006ABCDEFGHIJKLMN", request)

        assert result.case is None
        payload = mock_lambda.invoke_lambda_function_sync.call_args.kwargs["payload"]
        assert payload["params"]["case"] is None

    @patch("app.integration.crm.app_secrets")
    def test_update_opportunity_non_200_raises_crm_error(self, mock_secrets: MagicMock) -> None:
        mock_secrets.environment = "test"
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "statusCode": 500,
            "body": {"error": "update failed"},
        }
        service = CRMService(mock_lambda)

        partner_id = uuid4()
        with pytest.raises(CRMError, match="Failed to update opportunity"):
            service.update_opportunity(
                partner_id,
                "006ABCDEFGHIJKLMN",
                UpdateOpportunityRequest(
                    opportunity_data={"StageName": "Bank Statements Submitted"},
                    case_data={},
                    partner_id=partner_id,
                ),
            )


@pytest.mark.unit
class TestOfferService:
    def test_get_pre_existing_offers_returns_empty_dict(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {"body": {}}
        service = OfferService(mock_lambda)
        assert service.get_pre_existing_offers(uuid4(), ["RC-1"]) == {}

    def test_get_offer_data_returns_first_offer(self) -> None:
        mock_lambda = MagicMock()
        offer = PreExistingOffer(
            merchant_id="RC-1",
            offer_id="offer-1",
            url="https://example.com/offer",
            category=None,
            amount=1000.0,
            expires_at=datetime.now(UTC),
            readvance=False,
        )
        mock_lambda.invoke_lambda_function_sync.return_value = {"body": {"RC-1": offer.model_dump(mode="json")}}
        service = OfferService(mock_lambda)
        session = build_test_session_response(merchant_id="RC-1")
        assert service.get_offer_data(uuid4(), session) == offer

    def test_get_offer_data_selects_nested_decision_offer_id(self) -> None:
        fallback = PreExistingOffer(
            merchant_id="RC-1",
            offer_id="offer-1",
            url="https://example.com/offers/1",
            category=None,
            amount=1000.0,
            expires_at=datetime.now(UTC),
            readvance=False,
        )
        selected = PreExistingOffer(
            merchant_id="RC-1",
            offer_id="offer-2",
            url="https://example.com/offers/2",
            category=None,
            amount=2000.0,
            expires_at=datetime.now(UTC),
            readvance=False,
        )
        service = OfferService(MagicMock())
        service.get_pre_existing_offers = MagicMock(return_value={"first": fallback, "selected": selected})
        session = build_test_session_response(
            merchant_id="RC-1",
            decision={
                "decision_id": "decision-1",
                "decision": {"offer_id": "offer-2"},
                "outcome": "INCLUDED",
            },
        )

        assert service.get_offer_data(uuid4(), session) == selected

    def test_get_offer_data_raises_when_empty(self) -> None:
        mock_lambda = MagicMock()
        mock_lambda.invoke_lambda_function_sync.return_value = {"body": {}}
        service = OfferService(mock_lambda)
        session = build_test_session_response(merchant_id="27821234567")
        with pytest.raises(OfferNotFoundError):
            service.get_offer_data(uuid4(), session)

    def test_get_offer_data_raises_without_merchant_id(self) -> None:
        mock_lambda = MagicMock()
        service = OfferService(mock_lambda)
        session = build_test_session_response(merchant_id=None)
        with pytest.raises(OrchestratorServiceError, match="Merchant ID not found"):
            service.get_offer_data(uuid4(), session)
        mock_lambda.invoke_lambda_function_sync.assert_not_called()
