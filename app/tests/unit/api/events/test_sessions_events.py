"""Unit tests for session async event handlers."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.sessions import (
    handle_bureau_call,
    handle_crm_call,
    handle_session_merchant_webhook,
)
from app.mapping.models.responses.crm import CRMObjectResponse, CRMOpportunityResponse
from app.mapping.models.responses.pre_existing import (
    PreExistingAccount,
    PreExistingOffer,
)
from app.mapping.types import (
    BureauEntityType,
    EntityType,
    OpportunityStage,
    SessionStatus,
)
from app.tests.conftest import (
    TEST_CELLPHONE,
    TEST_COMPANY_REG,
    TEST_ID_NUMBER,
    build_test_session_response,
)
from app.utils.exceptions import OrchestratorServiceError, SessionNotFoundError

TEST_ENTITY_NAME = "Test Co"


def _merchant_payload(**overrides) -> dict:
    payload = {
        "id_number": TEST_ID_NUMBER,
        "company_registration_number": TEST_COMPANY_REG,
        "cellphone_number": TEST_CELLPHONE,
        "entity_name": TEST_ENTITY_NAME,
        "entity_type": EntityType.PTY_LIMITED.value,
        "industry_group": "Clothing / Textiles / Footwear",
        "industry": "Shoes / Footwear",
    }
    payload.update(overrides)
    return payload


def _session(session_id=None, **overrides):
    session_id = session_id or uuid4()
    defaults = {
        "session_id": session_id,
        "application_id": TEST_CELLPHONE,
        "status": SessionStatus.IN_PROGRESS.value,
        "merchant": _merchant_payload(),
    }
    defaults.update(overrides)
    return build_test_session_response(**defaults)


def _session_ready_for_crm(session_id=None, **overrides):
    """Session with individual bureau + contact name (CRM wait short-circuits)."""
    merchant = _merchant_payload(first_name="Test", last_name="User")
    if "merchant" in overrides:
        merchant = {**merchant, **overrides.pop("merchant")}
    return _session(
        session_id=session_id,
        bureau={"individual": uuid4()},
        merchant=merchant,
        **overrides,
    )


def _accounts() -> dict[str, PreExistingAccount]:
    return {
        "RC-026815": PreExistingAccount(
            entity_id="RC-026815",
            entity_name="Test Co",
            account_id="001TESTACCOUNTID",
        ),
    }


def _offers() -> dict[str, PreExistingOffer]:
    return {
        "RC-026815": PreExistingOffer(
            merchant_id="RC-026815",
            offer_id="offer-1",
            url="https://example.com/offer",
            category=None,
            amount=1000.0,
            expires_at=datetime.now(UTC),
            readvance=False,
        ),
    }


def _event(session) -> dict:
    return {"params": {"session_id": str(session.session_id)}}


def _stub_merchant_webhook(
    mock_get_session_service: MagicMock,
    mock_get_merchant_service: MagicMock,
    mock_session_local: MagicMock,
    session,
    updated=None,
    accounts=None,
    offers=None,
) -> tuple[MagicMock, MagicMock]:
    mock_session_local.return_value.__enter__.return_value = MagicMock()
    mock_session_svc = mock_get_session_service.return_value
    mock_merchant = mock_get_merchant_service.return_value
    mock_session_svc.get_session.return_value = session
    resolved_accounts = accounts if accounts is not None else _accounts()
    resolved_updated = updated or session
    if resolved_accounts:
        resolved_updated.pre_existing_records = {
            rc_number: {
                "account": account.model_dump(mode="json"),
                "offer": None,
            }
            for rc_number, account in resolved_accounts.items()
        }
    mock_session_svc.update_session.return_value = resolved_updated
    mock_merchant.process_pre_existing_accounts.return_value = resolved_accounts
    mock_merchant.process_pre_existing_offers.return_value = offers if offers is not None else {}
    return mock_session_svc, mock_merchant


def _invoke_params(mock_lambda: MagicMock, method_name: str, function_name: str) -> list[dict]:
    return [
        call.kwargs["payload"]["params"]
        for call in getattr(mock_lambda, method_name).call_args_list
        if call.kwargs["payload"]["async_function"] == function_name
    ]


def _async_params(mock_lambda: MagicMock, function_name: str) -> list[dict]:
    return _invoke_params(mock_lambda, "invoke_lambda_function_async", function_name)


def _sync_params(mock_lambda: MagicMock, function_name: str) -> list[dict]:
    return _invoke_params(mock_lambda, "invoke_lambda_function_sync", function_name)


def _bureau_entity_calls(mock_lambda: MagicMock) -> list[tuple[str, str]]:
    return [
        (params["entity_id"], params["entity_type"])
        for params in _sync_params(mock_lambda, "app.api.events.sessions.handle_bureau_call")
    ]


@pytest.mark.unit
class TestHandleSessionMerchantWebhook:
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_session_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            handle_session_merchant_webhook(_event(_session()))

        mock_get_merchant_service.return_value.process_pre_existing_accounts.assert_not_called()

    @patch("app.api.events.sessions.get_lambda_service")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_pre_existing_accounts_called_with_session_merchant(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
    ) -> None:
        session = _session()
        updated = _session(session.session_id)
        updated.status = SessionStatus.IN_PROGRESS.value
        _stub_merchant_webhook(
            mock_get_session_service,
            mock_get_merchant_service,
            mock_session_local,
            session,
            updated=updated,
        )

        handle_session_merchant_webhook(_event(session))

        mock_get_merchant_service.return_value.process_pre_existing_accounts.assert_called_once_with(
            cellphone_number=TEST_CELLPHONE,
            id_number=TEST_ID_NUMBER,
            company_registration_number=TEST_COMPANY_REG,
        )

    @patch("app.api.events.sessions.get_lambda_service")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_successful_flow_returns_in_progress_session(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
    ) -> None:
        session = _session()
        accounts = _accounts()
        offers = _offers()
        updated = _session(session.session_id)
        updated.status = SessionStatus.IN_PROGRESS.value
        mock_session_svc, mock_merchant = _stub_merchant_webhook(
            mock_get_session_service,
            mock_get_merchant_service,
            mock_session_local,
            session,
            updated=updated,
            accounts=accounts,
            offers=offers,
        )

        result = handle_session_merchant_webhook(_event(session))

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        assert parsed["status"] == SessionStatus.IN_PROGRESS.value
        mock_merchant.process_pre_existing_offers.assert_called_once_with(
            partner_id=session.partner_id,
            pre_existing_accounts=["RC-026815"],
        )
        update_kwargs = mock_session_svc.update_session.call_args.kwargs
        assert update_kwargs["status"] == SessionStatus.IN_PROGRESS.value
        assert "RC-026815" in update_kwargs["pre_existing_records"]
        assert (
            _async_params(
                mock_get_lambda_service.return_value,
                "app.api.events.sessions.handle_crm_call",
            )
            == []
        )

    @patch("app.api.events.sessions.get_lambda_service")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_schedules_individual_and_company_bureau_calls(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
    ) -> None:
        session = _session()
        updated = _session(session.session_id)
        _stub_merchant_webhook(
            mock_get_session_service,
            mock_get_merchant_service,
            mock_session_local,
            session,
            updated=updated,
        )

        handle_session_merchant_webhook(_event(session))

        assert set(_bureau_entity_calls(mock_get_lambda_service.return_value)) == {
            (TEST_ID_NUMBER, BureauEntityType.INDIVIDUAL.value),
            (TEST_COMPANY_REG, BureauEntityType.COMPANY.value),
        }

    @patch("app.api.events.sessions.get_lambda_service")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_schedules_only_individual_bureau_when_no_company_reg(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
    ) -> None:
        session = _session(merchant=_merchant_payload(company_registration_number=None))
        updated = _session(session.session_id, merchant=_merchant_payload(company_registration_number=None))
        _stub_merchant_webhook(
            mock_get_session_service,
            mock_get_merchant_service,
            mock_session_local,
            session,
            updated=updated,
        )

        handle_session_merchant_webhook(_event(session))

        assert _bureau_entity_calls(mock_get_lambda_service.return_value) == [
            (TEST_ID_NUMBER, BureauEntityType.INDIVIDUAL.value),
        ]

    @patch("app.api.events.sessions.get_lambda_service")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_schedules_crm_call_when_no_pre_existing_records(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_get_lambda_service: MagicMock,
    ) -> None:
        session = _session()
        updated = _session(session.session_id)
        _stub_merchant_webhook(
            mock_get_session_service,
            mock_get_merchant_service,
            mock_session_local,
            session,
            updated=updated,
            accounts={},
        )

        handle_session_merchant_webhook(_event(session))

        crm_params = _async_params(
            mock_get_lambda_service.return_value,
            "app.api.events.sessions.handle_crm_call",
        )
        assert crm_params == [{"session_id": str(session.session_id)}]


@pytest.mark.unit
class TestHandleBureauCall:
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_session_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            handle_bureau_call(
                {
                    "params": {
                        "session_id": str(uuid4()),
                        "entity_id": TEST_ID_NUMBER,
                        "entity_type": BureauEntityType.INDIVIDUAL.value,
                    }
                }
            )

        mock_get_merchant_service.return_value.process_bureau_evaluation.assert_not_called()

    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_successful_bureau_call_returns_session_json(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session()
        updated = _session(session.session_id)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = session
        mock_get_merchant_service.return_value.process_bureau_evaluation.return_value = updated

        result = handle_bureau_call(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "entity_id": TEST_ID_NUMBER,
                    "entity_type": BureauEntityType.INDIVIDUAL.value,
                }
            }
        )

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        mock_get_merchant_service.return_value.process_bureau_evaluation.assert_called_once_with(
            session,
            TEST_ID_NUMBER,
            BureauEntityType.INDIVIDUAL,
        )


def _crm_opportunity_response(opportunity_id: str = "006TESTOPPORTUNITY") -> CRMOpportunityResponse:
    return CRMOpportunityResponse(
        account=CRMObjectResponse(id="001TESTACCOUNT", status="created"),
        opportunity=CRMObjectResponse(id=opportunity_id, status="created"),
        contact=CRMObjectResponse(id="007TESTCONTACT", status="created"),
        case=CRMObjectResponse(id="008TESTCASE", status="created"),
    )


@pytest.mark.unit
class TestHandleCrmCall:
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_session_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            handle_crm_call({"params": {"session_id": str(uuid4())}})

        mock_get_merchant_service.return_value.process_crm_opportunity.assert_not_called()

    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_missing_merchant_id_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session_ready_for_crm(merchant_id=None)
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = session
        mock_get_merchant_service.return_value.process_crm_opportunity.side_effect = OrchestratorServiceError(
            "Merchant ID is required to create a CRM opportunity"
        )

        with pytest.raises(OrchestratorServiceError, match="Merchant ID is required"):
            handle_crm_call({"params": {"session_id": str(session.session_id)}})

        mock_get_merchant_service.return_value.process_crm_opportunity.assert_called_once()

    @patch("app.api.events.sessions.time.sleep")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_successful_crm_call_without_account_id(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        session = _session_ready_for_crm()
        updated = _session_ready_for_crm(session.session_id)
        updated.opportunity_id = "006TESTOPPORTUNITY"
        opportunity_response = _crm_opportunity_response()

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_merchant = mock_get_merchant_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_merchant.process_crm_opportunity.return_value = opportunity_response
        mock_session_svc.update_session.return_value = updated

        result = handle_crm_call({"params": {"session_id": str(session.session_id)}})

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        assert parsed["opportunity_id"] == "006TESTOPPORTUNITY"
        mock_sleep.assert_not_called()
        mock_merchant.process_crm_opportunity.assert_called_once_with(
            session,
            stage=OpportunityStage.BUSINESS_INFO_SUPPLIED,
            account_id=None,
        )
        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            opportunity_id="006TESTOPPORTUNITY",
            cases={"008TESTCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value},
        )

    @patch("app.api.events.sessions.time.sleep")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_successful_crm_call_with_account_id(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        session = _session_ready_for_crm()
        updated = _session_ready_for_crm(session.session_id)
        updated.opportunity_id = "006TESTOPPORTUNITY"
        account_id = "001TESTACCOUNTID"
        opportunity_response = _crm_opportunity_response()

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_merchant = mock_get_merchant_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_merchant.process_crm_opportunity.return_value = opportunity_response
        mock_session_svc.update_session.return_value = updated

        result = handle_crm_call(
            {
                "params": {
                    "session_id": str(session.session_id),
                    "account_id": account_id,
                }
            }
        )

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        mock_sleep.assert_not_called()
        mock_merchant.process_crm_opportunity.assert_called_once_with(
            session,
            stage=OpportunityStage.BUSINESS_INFO_SUPPLIED,
            account_id=account_id,
        )
        mock_session_svc.update_session.assert_called_once_with(
            session_id=session.session_id,
            opportunity_id="006TESTOPPORTUNITY",
            cases={"008TESTCASE": OpportunityStage.BUSINESS_INFO_SUPPLIED.value},
        )

    @patch("app.api.events.sessions.logger")
    @patch("app.api.events.sessions.time.sleep")
    @patch("app.api.events.sessions.SessionLocal")
    @patch("app.api.events.sessions.get_merchant_service")
    @patch("app.api.events.sessions.get_session_service")
    def test_crm_call_proceeds_without_bureau_after_wait(
        self,
        mock_get_session_service: MagicMock,
        mock_get_merchant_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
        mock_logger: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.sessions._BUREAU_WAIT_ATTEMPTS", 2)
        monkeypatch.setattr("app.api.events.sessions._BUREAU_WAIT_SECONDS", 0)

        session = _session()  # no individual bureau
        updated = _session(session.session_id)
        updated.opportunity_id = "006TESTOPPORTUNITY"
        opportunity_response = _crm_opportunity_response()

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_merchant = mock_get_merchant_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_merchant.process_crm_opportunity.return_value = opportunity_response
        mock_session_svc.update_session.return_value = updated

        result = handle_crm_call({"params": {"session_id": str(session.session_id)}})

        assert json.loads(result)["opportunity_id"] == "006TESTOPPORTUNITY"
        assert mock_sleep.call_count == 2
        mock_logger.warning.assert_called_once()
        assert "without individual bureau contact name" in mock_logger.warning.call_args.args[0]
        mock_merchant.process_crm_opportunity.assert_called_once()
