"""Unit tests for MerchantService."""

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest

from app.integration.bureau import BureauService
from app.mapping.models.responses.pre_existing import (
    PreExistingAccount,
    PreExistingOffer,
)
from app.mapping.models.responses.sessions import (
    SessionAnalyticsResponse,
    SessionResponse,
)
from app.mapping.types import (
    BureauEntityType,
    EntityType,
    OpportunityStage,
    SessionStatus,
    SessionType,
)
from app.services.cases import CaseService
from app.services.merchant import MerchantService
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    build_test_bureau_response,
)
from app.utils.exceptions import OrchestratorServiceError


def _session(session_id: UUID | None = None) -> SessionResponse:
    session_id = session_id or uuid4()
    return SessionResponse(
        session_id=session_id,
        partner_id=uuid4(),
        merchant_id="+27821234567",
        application_id=TEST_CELLPHONE,
        session_type=SessionType.FAAS.value,
        status=SessionStatus.IN_PROGRESS.value,
        uploads=0,
        responses=0,
        data={"uploads": [], "responses": []},
        decision=None,
        offer=None,
        merchant=None,
        bureau=None,
        bureau_data=None,
        otp_data={"verified_at": datetime.now().isoformat(), "status": "approved"},
        consent_data=None,
        pre_existing_records=None,
        otp=True,
        consent=False,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )


def _offer() -> PreExistingOffer:
    return PreExistingOffer(
        merchant_id="acc-1",
        offer_id="offer-1",
        url="https://example.com/offer",
        category=None,
        amount=1000.0,
        expires_at=datetime.now(UTC),
        readvance=False,
    )


def _merchant_service(
    session_service: MagicMock | None = None,
    bureau_service: MagicMock | None = None,
    offer_service: MagicMock | None = None,
    crm_service: MagicMock | None = None,
) -> MerchantService:
    bureau = bureau_service or MagicMock()
    if bureau_service is None:
        bureau.evaluate_score.side_effect = BureauService.evaluate_score
    return MerchantService(
        session_service or MagicMock(),
        bureau,
        offer_service or MagicMock(),
        crm_service or MagicMock(),
        CaseService(),
    )


@pytest.mark.unit
class TestMerchantServiceBureauEvaluation:
    @patch("app.services.merchant.app_secrets")
    def test_bureau_evaluation_disabled_persists_mock_data(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_bureau_evaluation = False
        session = _session()
        bureau_data = build_test_bureau_response(
            entity_type=BureauEntityType.INDIVIDUAL,
            entity_details=None,
        )
        updated = _session(session.session_id)
        mock_session_svc = MagicMock()
        mock_session_svc.update_session.return_value = updated
        mock_bureau_svc = MagicMock()
        mock_bureau_svc.get_mock_bureau_data.return_value = bureau_data
        service = _merchant_service(mock_session_svc, mock_bureau_svc)

        result = service.process_bureau_evaluation(session, TEST_CELLPHONE, BureauEntityType.INDIVIDUAL)

        assert result == updated
        mock_bureau_svc.get_mock_bureau_data.assert_called_once_with(TEST_CELLPHONE, BureauEntityType.INDIVIDUAL)
        mock_bureau_svc.get_bureau_evaluation.assert_not_called()
        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            bureau={"individual": bureau_data.model_dump(mode="json")},
            merchant=session.merchant or {},
        )

    def test_bureau_evaluation_pass_updates_session(self) -> None:
        session = _session()
        bureau_data = build_test_bureau_response(
            entity_type=BureauEntityType.COMPANY,
            entity_id=TEST_COMPANY_REG,
        )
        updated = _session(session.session_id)
        updated.bureau = bureau_data.id

        mock_session_svc = MagicMock()
        mock_session_svc.update_session.return_value = updated
        mock_bureau_svc = MagicMock()
        mock_bureau_svc.get_bureau_evaluation.return_value = bureau_data

        service = _merchant_service(mock_session_svc, mock_bureau_svc)

        result = service.process_bureau_evaluation(session, TEST_COMPANY_REG, BureauEntityType.COMPANY)

        assert result == updated
        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            bureau={"company": bureau_data.model_dump(mode="json")},
            merchant={**(session.merchant or {}), "first_name": "Test", "last_name": "User"},
        )

    def test_bureau_evaluation_fail_still_persists_bureau_data(self) -> None:
        session = _session()
        bureau_data = build_test_bureau_response(
            entity_type=BureauEntityType.COMPANY,
            entity_id=TEST_COMPANY_REG,
        )
        updated = _session(session.session_id)
        updated.bureau = bureau_data.id

        mock_session_svc = MagicMock()
        mock_session_svc.update_session.return_value = updated
        mock_bureau_svc = MagicMock()
        mock_bureau_svc.get_bureau_evaluation.return_value = bureau_data

        service = _merchant_service(mock_session_svc, mock_bureau_svc)

        result = service.process_bureau_evaluation(session, TEST_COMPANY_REG, BureauEntityType.COMPANY)

        assert result == updated
        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            bureau={"company": bureau_data.model_dump(mode="json")},
            merchant={**(session.merchant or {}), "first_name": "Test", "last_name": "User"},
        )

    def test_bureau_evaluation_merges_name_into_existing_merchant(self) -> None:
        session = _session()
        session.merchant = {"entity_type": "company"}
        bureau_data = build_test_bureau_response(
            entity_type=BureauEntityType.COMPANY,
            entity_id=TEST_COMPANY_REG,
        )

        mock_session_svc = MagicMock()
        mock_session_svc.update_session.return_value = session
        mock_bureau_svc = MagicMock()
        mock_bureau_svc.get_bureau_evaluation.return_value = bureau_data

        service = _merchant_service(mock_session_svc, mock_bureau_svc)

        service.process_bureau_evaluation(session, TEST_COMPANY_REG, BureauEntityType.COMPANY)

        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            bureau={"company": bureau_data.model_dump(mode="json")},
            merchant={"entity_type": "company", "first_name": "Test", "last_name": "User"},
        )

    def test_bureau_evaluation_allows_missing_entity_details(self) -> None:
        session = _session()
        bureau_data = build_test_bureau_response(
            entity_type=BureauEntityType.COMPANY,
            entity_id=TEST_COMPANY_REG,
            entity_details=None,
        )
        mock_session_svc = MagicMock()
        mock_session_svc.update_session.return_value = session
        mock_bureau_svc = MagicMock()
        mock_bureau_svc.get_bureau_evaluation.return_value = bureau_data

        service = _merchant_service(mock_session_svc, mock_bureau_svc)
        service.process_bureau_evaluation(session, TEST_COMPANY_REG, BureauEntityType.COMPANY)

        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            bureau={"company": bureau_data.model_dump(mode="json")},
            merchant=session.merchant or {},
        )


@pytest.mark.unit
class TestMerchantServicePreExistingAccounts:
    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_accounts_disabled_returns_empty_dict(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_accounts = False
        mock_crm_svc = MagicMock()
        service = _merchant_service(crm_service=mock_crm_svc)

        result = service.process_pre_existing_accounts(
            cellphone_number=TEST_CELLPHONE,
            id_number=TEST_ID_NUMBER,
            company_registration_number=TEST_COMPANY_REG,
        )

        assert result == {}
        mock_crm_svc.get_existing_accounts.assert_not_called()

    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_accounts_fetches_from_crm(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_accounts = True
        accounts = {
            "acc-1": PreExistingAccount(
                entity_id=TEST_ID_NUMBER,
                entity_name="Example Co",
                account_id="acc-1",
            )
        }
        mock_crm_svc = MagicMock()
        mock_crm_svc.get_existing_accounts.return_value = accounts
        service = _merchant_service(crm_service=mock_crm_svc)

        result = service.process_pre_existing_accounts(
            cellphone_number=TEST_CELLPHONE,
            id_number=TEST_ID_NUMBER,
            company_registration_number=TEST_COMPANY_REG,
        )

        assert result == accounts
        mock_crm_svc.get_existing_accounts.assert_called_once_with(
            TEST_CELLPHONE,
            TEST_ID_NUMBER,
            TEST_COMPANY_REG,
        )

    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_accounts_exception_returns_empty_dict(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_accounts = True
        mock_crm_svc = MagicMock()
        mock_crm_svc.get_existing_accounts.side_effect = RuntimeError("crm down")
        service = _merchant_service(crm_service=mock_crm_svc)

        result = service.process_pre_existing_accounts(
            cellphone_number=TEST_CELLPHONE,
            id_number=TEST_ID_NUMBER,
            company_registration_number=None,
        )

        assert result == {}


@pytest.mark.unit
class TestMerchantServicePreExistingOffers:
    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_offers_disabled_returns_empty_dict(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_offers = False

        service = _merchant_service()
        result = service.process_pre_existing_offers(
            partner_id=uuid4(),
            pre_existing_accounts=["acc-1"],
        )

        assert result == {}

    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_offers_no_accounts_returns_empty_dict(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_offers = True

        service = _merchant_service()
        result = service.process_pre_existing_offers(
            partner_id=uuid4(),
            pre_existing_accounts=[],
        )

        assert result == {}

    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_offers_fetches_offers_by_rc_number(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_offers = True
        partner_id = uuid4()
        offers = {"acc-1": _offer()}

        mock_offer_svc = MagicMock()
        mock_offer_svc.get_pre_existing_offers.return_value = offers

        service = _merchant_service(offer_service=mock_offer_svc)

        result = service.process_pre_existing_offers(
            partner_id=partner_id,
            pre_existing_accounts=["acc-1"],
        )

        assert result == offers
        mock_offer_svc.get_pre_existing_offers.assert_called_once_with(partner_id, ["acc-1"])

    @patch("app.services.merchant.app_secrets")
    def test_pre_existing_offers_exception_returns_empty_dict(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_pre_existing_offers = True
        mock_offer_svc = MagicMock()
        mock_offer_svc.get_pre_existing_offers.side_effect = RuntimeError("offer service down")
        service = _merchant_service(offer_service=mock_offer_svc)

        result = service.process_pre_existing_offers(
            partner_id=uuid4(),
            pre_existing_accounts=["acc-1"],
        )

        assert result == {}


@pytest.mark.unit
class TestMerchantServiceCRMOpportunity:
    @patch("app.services.merchant.app_secrets")
    def test_crm_opportunity_disabled_returns_mock_response(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_crm_opportunity = False
        session = _session()
        session.merchant_id = "RC-026815"
        session.merchant = {
            "id_number": "9001015800088",
            "company_registration_number": TEST_COMPANY_REG,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
            "industry": "Shoes / Footwear",
        }
        analytics = SessionAnalyticsResponse(session_id=session.session_id, gcl_id=None, ga4_id=None)
        mock_response = MagicMock()
        mock_crm_svc = MagicMock()
        mock_crm_svc.create_mock_opportunity.return_value = mock_response
        mock_session_svc = MagicMock()
        mock_session_svc.get_analytics.return_value = analytics
        service = _merchant_service(session_service=mock_session_svc, crm_service=mock_crm_svc)

        result = service.process_crm_opportunity(
            session,
            OpportunityStage.BUSINESS_INFO_SUPPLIED,
        )

        assert result == mock_response
        mock_crm_svc.create_mock_opportunity.assert_called_once_with()
        mock_crm_svc.create_opportunity.assert_not_called()

    @patch("app.services.cases.app_secrets")
    @patch("app.services.merchant.app_secrets")
    def test_crm_opportunity_enabled_creates_opportunity(
        self,
        mock_secrets: MagicMock,
        mock_case_secrets: MagicMock,
    ) -> None:
        mock_secrets.enable_crm_opportunity = True
        mock_case_secrets.s2o_base_url = "https://business.funding.gotyme.co.za/"
        session = _session()
        session.merchant_id = "RC-026815"
        session.merchant = {
            "id_number": "9001015800088",
            "company_registration_number": TEST_COMPANY_REG,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
            "industry_group": "Clothing / Textiles / Footwear",
            "industry": "Shoes / Footwear",
        }
        analytics = SessionAnalyticsResponse(
            session_id=session.session_id, gcl_id="gcl-1", ga4_id="ga4-1", utm_source="google"
        )
        mock_response = MagicMock()
        mock_crm_svc = MagicMock()
        mock_crm_svc.create_opportunity.return_value = mock_response
        mock_session_svc = MagicMock()
        mock_session_svc.get_analytics.return_value = analytics
        service = _merchant_service(session_service=mock_session_svc, crm_service=mock_crm_svc)

        result = service.process_crm_opportunity(
            session,
            OpportunityStage.BUSINESS_INFO_SUPPLIED,
            account_id="acc-1",
        )

        assert result == mock_response
        mock_crm_svc.create_opportunity.assert_called_once()
        call_args = mock_crm_svc.create_opportunity.call_args
        request = call_args.kwargs["request"]
        assert call_args.args[0] == session.partner_id
        assert call_args.args[1] == session.merchant_id
        assert request.merchant_data.industry_group == "Clothing / Textiles / Footwear"
        assert request.merchant_data.industry == "Shoes / Footwear"
        assert request.opportunity_data == {
            "stage_name": OpportunityStage.BUSINESS_INFO_SUPPLIED.value,
            "session_id": str(session.session_id),
            "next_step": "Contact Customer to Upload Bank Statements",
            "source": "Tiffany/FaaS",
            "score": None,
        }
        case_data = request.case_data
        assert case_data["subject"] == "Tiffany - Business Info Supplied - Example Co"
        assert case_data["status"] == "New"
        assert case_data["origin"] == "Tiffany/FaaS"
        description = case_data["description"]
        assert "Work item: Business information supplied; bank statements outstanding" in description
        assert f"Session ID: {session.session_id}" in description
        assert "Business: Example Co" in description
        assert f"Customer phone: {TEST_CELLPHONE}" in description
        assert "Customer name:" not in description
        assert "Documents outstanding" not in description
        assert "9001015800088" not in description
        assert "https://business.funding.gotyme.co.za/" in description
        assert request.analytics == {
            "gcl_id": "gcl-1",
            "ga4_id": "ga4-1",
            "utm_source": "google",
            "utm_medium": None,
            "utm_campaign": None,
            "utm_content": None,
        }
        assert call_args.kwargs["account_id"] == "acc-1"
        mock_crm_svc.create_mock_opportunity.assert_not_called()

    def test_crm_opportunity_requires_merchant_id(self) -> None:
        session = _session()
        session.merchant_id = None
        service = _merchant_service()

        with pytest.raises(OrchestratorServiceError, match="Merchant ID is required"):
            service.process_crm_opportunity(
                session,
                OpportunityStage.BUSINESS_INFO_SUPPLIED,
            )


@pytest.mark.unit
class TestMerchantServiceCRMOpportunityUpdate:
    def test_requires_opportunity_id(self) -> None:
        session = _session()
        session.opportunity_id = None
        service = _merchant_service()

        with pytest.raises(OrchestratorServiceError, match="Opportunity ID is required"):
            service.process_crm_opportunity_update(session, OpportunityStage.BANK_STATEMENTS_SUBMITTED)

    @patch("app.services.merchant.app_secrets")
    def test_disabled_returns_mock_response(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_crm_opportunity = False
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        mock_response = MagicMock()
        mock_crm_svc = MagicMock()
        mock_crm_svc.update_mock_opportunity.return_value = mock_response
        service = _merchant_service(crm_service=mock_crm_svc)

        result = service.process_crm_opportunity_update(session, OpportunityStage.BANK_STATEMENTS_SUBMITTED)

        assert result == mock_response
        mock_crm_svc.update_mock_opportunity.assert_called_once_with(include_case=False)
        mock_crm_svc.update_opportunity.assert_not_called()

    @patch("app.services.merchant.app_secrets")
    def test_enabled_updates_opportunity(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_crm_opportunity = True
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
            "first_name": "Ada",
            "last_name": "Lovelace",
        }
        mock_response = MagicMock()
        mock_crm_svc = MagicMock()
        mock_crm_svc.update_opportunity.return_value = mock_response
        service = _merchant_service(crm_service=mock_crm_svc)

        result = service.process_crm_opportunity_update(session, OpportunityStage.INVALID_BANK_STATEMENTS)

        assert result == mock_response
        request = mock_crm_svc.update_opportunity.call_args.args[2]
        case_data = request.case_data
        description = case_data["description"]
        assert case_data["subject"] == f"Tiffany - {OpportunityStage.INVALID_BANK_STATEMENTS.value} - Example Co"
        assert case_data["status"] == "New"
        assert "Work item: Uploaded documents could not be processed as bank statements" in description
        assert "Customer name:" not in description
        assert "Customer phone:" not in description
        assert "Scanned statements:" in description
        assert TEST_ID_NUMBER not in description
        assert request.opportunity_data == {
            "stage_name": OpportunityStage.INVALID_BANK_STATEMENTS.value,
            "next_step": "Inspect Cloud Docs and contact customer to upload legitimate bank statement PDF's",
            "source": "Tiffany/FaaS",
            "session_id": str(session.session_id),
            "score": None,
        }
        assert request.partner_id == session.partner_id
        mock_crm_svc.update_opportunity.assert_called_once_with(
            session.partner_id,
            session.opportunity_id,
            request,
        )
        mock_crm_svc.update_mock_opportunity.assert_not_called()

    @patch("app.services.merchant.app_secrets")
    def test_salesforce_session_sends_next_step_and_source(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_crm_opportunity = True
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.session_type = SessionType.SALESFORCE.value
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": "NONE",
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
            "first_name": "Ada",
            "last_name": "NONE",
        }
        mock_crm_svc = MagicMock()
        service = _merchant_service(crm_service=mock_crm_svc)

        service.process_crm_opportunity_update(session, OpportunityStage.BUSINESS_INFO_SUPPLIED)

        request = mock_crm_svc.update_opportunity.call_args.args[2]
        case_data = request.case_data
        assert case_data["subject"] == "Tiffany - Business Info Supplied - Example Co"
        assert "Customer name:" not in case_data["description"]
        assert "Customer phone:" not in case_data["description"]
        assert request.opportunity_data == {
            "stage_name": OpportunityStage.BUSINESS_INFO_SUPPLIED.value,
            "next_step": "Contact Customer to Upload Bank Statements",
            "source": "Salesforce S2O",
            "session_id": str(session.session_id),
            "score": None,
        }
        mock_crm_svc.update_opportunity.assert_called_once_with(
            session.partner_id,
            session.opportunity_id,
            request,
        )

    @patch("app.services.merchant.app_secrets")
    def test_business_info_case_includes_customer_name_when_both_names_are_present(
        self, mock_secrets: MagicMock
    ) -> None:
        mock_secrets.enable_crm_opportunity = True
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
            "first_name": "Ada",
            "last_name": "Lovelace",
        }
        mock_crm_svc = MagicMock()
        service = _merchant_service(crm_service=mock_crm_svc)

        service.process_crm_opportunity_update(session, OpportunityStage.BUSINESS_INFO_SUPPLIED)

        description = mock_crm_svc.update_opportunity.call_args.args[2].case_data["description"]
        assert "Customer name: Ada Lovelace" in description
        assert f"Customer phone: {TEST_CELLPHONE}" in description
        assert TEST_ID_NUMBER not in description

    @patch("app.services.merchant.app_secrets")
    def test_submitted_statements_update_the_opportunity_without_a_case(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_crm_opportunity = True
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        mock_crm_svc = MagicMock()
        service = _merchant_service(crm_service=mock_crm_svc)

        service.process_crm_opportunity_update(session, OpportunityStage.BANK_STATEMENTS_SUBMITTED)

        request = mock_crm_svc.update_opportunity.call_args.args[2]
        assert request.case_data is None
        assert request.opportunity_data["stage_name"] == OpportunityStage.BANK_STATEMENTS_SUBMITTED.value
        assert request.opportunity_data["next_step"] == "Wait for Reclassification or Check for Synopsis"

    @patch("app.services.merchant.app_secrets")
    def test_insufficient_statements_use_the_upload_action(self, mock_secrets: MagicMock) -> None:
        mock_secrets.enable_crm_opportunity = True
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        mock_crm_svc = MagicMock()
        service = _merchant_service(crm_service=mock_crm_svc)

        service.process_crm_opportunity_update(session, OpportunityStage.INSUFFICIENT_BANK_STATEMENTS)

        request = mock_crm_svc.update_opportunity.call_args.args[2]
        opportunity_data = request.opportunity_data
        description = request.case_data["description"]
        assert opportunity_data["next_step"] == (
            "Contact Customer and explain the missing periods - Refer to Description on Opportunity for Details"
        )
        assert "Work item: Insufficient Bank Statements" in description
        assert "latest six months of official PDF bank statements" in description

    @patch("app.services.cases.app_secrets")
    @patch("app.services.merchant.app_secrets")
    def test_company_bureau_score_is_sent_and_upload_url_comes_from_secrets(
        self,
        mock_secrets: MagicMock,
        mock_case_secrets: MagicMock,
    ) -> None:
        mock_secrets.enable_crm_opportunity = True
        mock_case_secrets.s2o_base_url = "https://upload.example/"
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        session.merchant = {
            "id_number": TEST_ID_NUMBER,
            "cellphone_number": TEST_CELLPHONE,
            "entity_name": "Example Co",
            "entity_type": EntityType.PTY_LIMITED.value,
        }
        session.bureau_data = {
            "individual": {"features": {"individual_score": 410}},
            "company": {"features": {"company_score": 640}},
        }
        mock_crm_svc = MagicMock()
        service = _merchant_service(crm_service=mock_crm_svc)

        service.process_crm_opportunity_update(session, OpportunityStage.INVALID_BANK_STATEMENTS)

        request = mock_crm_svc.update_opportunity.call_args.args[2]
        assert request.opportunity_data["score"] == 640
        assert request.partner_id == session.partner_id
        assert "https://upload.example/" in request.case_data["description"]

    def test_bureau_score_ignores_blank_values_and_uses_compuscore(self) -> None:
        score = BureauService.evaluate_score(
            {
                "ignored": "not-a-record",
                "company": {"features": {"company_score": "not-a-number", "compuscore": 512}},
            }
        )

        assert score == 512

    def test_bureau_score_returns_none_without_a_numeric_score(self) -> None:
        assert BureauService.evaluate_score(None) is None
        assert BureauService.evaluate_score({}) is None
        assert (
            BureauService.evaluate_score(
                {
                    "blank": {"features": {"company_score": "", "compuscore": None}},
                    "unusable": {"features": {"company_score": ["not-a-number"]}},
                    "ignored": {"features": "not-a-dict"},
                }
            )
            is None
        )

    @patch("app.services.cases.app_secrets")
    def test_bank_statements_submitted_description_uses_the_generic_upload_action(
        self, mock_case_secrets: MagicMock
    ) -> None:
        mock_case_secrets.s2o_base_url = "https://upload.example/"
        session = _session()

        description = CaseService().build_description(
            session,
            OpportunityStage.BANK_STATEMENTS_SUBMITTED,
            {"entity_name": "Example Co"},
        )

        assert "Work item: Bank Statements Submitted" in description
        assert (
            "Required action: Advise them to visit https://upload.example/, "
            "verify their cellphone number using the OTP, and upload the statements."
        ) in description

    def test_unknown_stage_and_session_type_raise(self) -> None:
        session = _session()
        session.session_type = "partner"
        case_service = CaseService()

        with pytest.raises(OrchestratorServiceError, match="Invalid stage"):
            case_service.build_next_step("not-a-stage")  # type: ignore[arg-type]
        with pytest.raises(OrchestratorServiceError, match="Invalid session type"):
            case_service.build_opportunity_source(session)
