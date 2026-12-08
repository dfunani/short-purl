"""Unit tests for offer async event handlers."""

import json
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.offers import handle_offer_webhook
from app.mapping.models.responses.pre_existing import PreExistingOffer
from app.mapping.types import SessionStatus
from app.tests.conftest import TEST_CELLPHONE, build_test_session_response
from app.utils.exceptions import (
    OfferNotFoundError,
    OrchestratorServiceError,
    SessionNotFoundError,
)


def _session(session_id=None):
    session_id = session_id or uuid4()
    return build_test_session_response(
        session_id=session_id,
        application_id=TEST_CELLPHONE,
        merchant_id="merchant-uuid-123",
        status=SessionStatus.COMPLETED.value,
    )


def _offer() -> PreExistingOffer:
    return PreExistingOffer(
        merchant_id="merchant-uuid-123",
        offer_id=str(uuid4()),
        url="https://example.com/offer",
        category=None,
        amount=1000.0,
        expires_at=datetime.now(UTC),
        readvance=False,
    )


@pytest.mark.unit
class TestHandleOfferWebhook:
    @patch("app.api.events.offers.SessionLocal")
    @patch("app.api.events.offers.get_offer_service")
    @patch("app.api.events.offers.get_session_service")
    def test_session_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_offer_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session_id = uuid4()
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            handle_offer_webhook({"params": {"session_id": str(session_id)}})

        mock_get_offer_service.return_value.get_offer_data.assert_not_called()

    @patch("app.api.events.offers.SessionLocal")
    @patch("app.api.events.offers.get_offer_service")
    @patch("app.api.events.offers.get_session_service")
    def test_missing_merchant_id_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_offer_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = build_test_session_response(merchant_id=None)
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_offer_svc = mock_get_offer_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_offer_svc.get_offer_data.side_effect = OrchestratorServiceError("Merchant ID not found for session")

        with pytest.raises(OrchestratorServiceError):
            handle_offer_webhook({"params": {"session_id": str(session.session_id)}})

        mock_offer_svc.get_offer_data.assert_called_once_with(
            session.partner_id,
            session,
        )
        mock_session_svc.update_session.assert_not_called()

    @patch("app.api.events.offers.SessionLocal")
    @patch("app.api.events.offers.get_offer_service")
    @patch("app.api.events.offers.get_session_service")
    def test_offer_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_offer_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session()
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_get_offer_service.return_value.get_offer_data.side_effect = OfferNotFoundError("No offer found")

        with pytest.raises(OfferNotFoundError):
            handle_offer_webhook({"params": {"session_id": str(session.session_id)}})

        mock_session_svc.update_session.assert_not_called()

    @patch("app.api.events.offers.SessionLocal")
    @patch("app.api.events.offers.get_offer_service")
    @patch("app.api.events.offers.get_session_service")
    def test_offer_found_updates_session(
        self,
        mock_get_session_service: MagicMock,
        mock_get_offer_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session()
        offer = _offer()
        updated = _session(session.session_id)
        updated.offer = offer.model_dump(mode="json")

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_offer_svc = mock_get_offer_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_offer_svc.get_offer_data.return_value = offer
        mock_session_svc.update_session.return_value = updated

        result = handle_offer_webhook({"params": {"session_id": str(session.session_id)}})

        parsed = json.loads(result)
        assert parsed["session_id"] == str(session.session_id)
        assert parsed["offer"] == offer.model_dump(mode="json")
        mock_offer_svc.get_offer_data.assert_called_once_with(
            session.partner_id,
            session,
        )
        mock_session_svc.update_session.assert_called_once_with(
            session.session_id,
            offer=offer.model_dump(mode="json"),
        )
