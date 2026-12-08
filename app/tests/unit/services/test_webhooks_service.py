"""Unit tests for WebhooksService.

WebhooksService persists webhook payloads via an injected SessionService, so
these tests construct ``WebhooksService(mock_session_service, mock_communications_service)``
directly.

Covered methods:
- update_document_response
- update_document_decision
"""

from datetime import datetime
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from app.mapping.models.requests.integrations import (
    DatabricksDecision,
    DocToDataWebhookRequest,
)
from app.mapping.models.responses.webhooks import (
    DatabricksWebhookResponse,
    DocToDataWebhookResponse,
)
from app.mapping.types import MessageChannel, MessageTemplate, SessionStatus, SessionType
from app.services.webhooks import WebhooksService
from app.tests.conftest import TEST_CELLPHONE
from app.utils.exceptions import OrchestratorServiceError, SessionNotFoundError


def _session_with_data(data: dict[str, Any] | None = None) -> MagicMock:
    session = MagicMock()
    session.data = data if data is not None else {"uploads": [], "responses": []}
    return session


@pytest.mark.unit
class TestWebhooksServiceDocToData:
    """WebhooksService.update_document_response"""

    @pytest.fixture
    def session_id(self) -> UUID:
        return uuid4()

    @pytest.fixture
    def doc_to_data_request(self, random_provider_name: str) -> DocToDataWebhookRequest:
        return DocToDataWebhookRequest(
            event_type="callback",
            document_id=str(uuid4()),
            filename="test.pdf",
            status="completed",
            s3_bucket="test.pdf",
            s3_key="doc/provider/test.pdf",
            ocr_result_s3_key="test.pdf",
            error_message=None,
            timestamp=datetime.now().isoformat(),
            provider_name=random_provider_name,
        )

    def test_update_document_response_success(
        self,
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        upload = {"document_id": doc_to_data_request.document_id, "status": "submitted"}
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = _session_with_data({"uploads": [upload], "responses": []})

        updated = MagicMock()
        updated.session_id = session_id
        updated.uploads = 1
        updated.responses = 1
        updated.opportunity_id = "006TESTOPPORTUNITY"
        mock_session_svc.update_session.return_value = updated

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_response(session_id, doc_to_data_request)

        assert isinstance(result, DocToDataWebhookResponse)
        assert result.session_id == session_id
        assert result.message == "Document response updated"
        mock_session_svc.get_session.assert_called_once_with(session_id, lock=True)
        mock_session_svc.update_session.assert_called_once()

    def test_update_document_response_appends_response(
        self,
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        upload = {"document_id": doc_to_data_request.document_id, "status": "submitted"}
        session = _session_with_data(
            {
                "uploads": [upload],
                "responses": [{"document_id": "old", "status": "pending"}],
            }
        )
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session

        updated = MagicMock()
        updated.session_id = session_id
        updated.uploads = 1
        updated.responses = 2
        updated.opportunity_id = "006TESTOPPORTUNITY"
        mock_session_svc.update_session.return_value = updated

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_response(session_id, doc_to_data_request)

        responses = session.data["responses"]
        assert len(responses) == 2
        assert responses[0]["document_id"] == "old"
        assert responses[1]["filename"] == "test.pdf"
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["responses"] == 2

    def test_update_document_response_session_not_found(
        self,
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = SessionNotFoundError("Session not found")

        service = WebhooksService(mock_session_svc, MagicMock())
        with pytest.raises(SessionNotFoundError):
            service.update_document_response(session_id, doc_to_data_request)

    def test_update_document_response_wraps_unexpected_errors(
        self,
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = RuntimeError("boom")

        service = WebhooksService(mock_session_svc, MagicMock())
        with pytest.raises(OrchestratorServiceError, match="Failed to update document responses"):
            service.update_document_response(session_id, doc_to_data_request)


@pytest.mark.unit
class TestWebhooksServiceDecision:
    """WebhooksService.update_document_decision"""

    @pytest.fixture(autouse=True)
    def _enable_communications(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("app.services.webhooks.app_secrets.is_communications_enabled", True)

    @pytest.fixture
    def session_id(self) -> UUID:
        return uuid4()

    def _decision(
        self,
        outcome: str | None,
        decision: dict[str, Any] | None = None,
    ) -> DatabricksDecision:
        return DatabricksDecision(
            decision_id=str(uuid4()),
            decision=decision if decision is not None else {"score": 0.95},
            outcome=outcome,
        )

    def _updated(
        self,
        session_id: UUID,
        status: str,
        *,
        session_type: str = SessionType.FAAS.value,
        merchant_id: str | None = "test",
    ) -> MagicMock:
        return MagicMock(
            session_id=session_id,
            partner_id=uuid4(),
            merchant_id=merchant_id,
            application_id=TEST_CELLPHONE,
            status=status,
            session_type=session_type,
        )

    def test_update_decision_included_maps_to_completed(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        decision = self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"})
        result = service.update_document_decision(session_id, decision)

        assert isinstance(result, DatabricksWebhookResponse)
        assert result.status == SessionStatus.COMPLETED.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.COMPLETED.value
        assert kwargs["decision"] == decision.model_dump(mode="json")
        assert kwargs["review"] is None
        mock_communications_svc.enqueue.assert_called_once()
        enqueue_args = mock_communications_svc.enqueue.call_args
        assert enqueue_args.args[1] == MessageTemplate.OFFER_APPROVED
        assert enqueue_args.kwargs["event_key"] == decision.decision_id
        assert enqueue_args.kwargs["channel"] == MessageChannel.WHATSAPP

    def test_update_decision_persists_offer_id_from_decision(self, session_id: UUID) -> None:
        offer_id = str(uuid4())
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": offer_id, "offer_category": "loan"}),
        )

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["offer"] == {"offer_id": offer_id}

    def test_update_decision_excluded_maps_to_completed(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_decision(
            session_id,
            self._decision("EXCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        assert result.status == SessionStatus.COMPLETED.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.COMPLETED.value
        assert kwargs["offer"]["offer_id"]

    def test_update_decision_included_from_evaluating_partial_maps_to_completed_partial(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING_PARTIAL.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED_PARTIAL.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        assert result.status == SessionStatus.COMPLETED_PARTIAL.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.COMPLETED_PARTIAL.value

    def test_update_decision_excluded_from_evaluating_partial_maps_to_completed_partial(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING_PARTIAL.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED_PARTIAL.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_decision(
            session_id,
            self._decision("EXCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        assert result.status == SessionStatus.COMPLETED_PARTIAL.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.COMPLETED_PARTIAL.value

    def test_update_decision_pre_approved_from_evaluating_maps_to_approved(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.APPROVED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_decision(
            session_id,
            self._decision("PRE_APPROVED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        assert result.status == SessionStatus.APPROVED.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.APPROVED.value

    def test_update_decision_pre_approved_from_evaluating_partial_maps_to_approved_partial(
        self, session_id: UUID
    ) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING_PARTIAL.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.APPROVED_PARTIAL.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_decision(
            session_id,
            self._decision("PRE_APPROVED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        assert result.status == SessionStatus.APPROVED_PARTIAL.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.APPROVED_PARTIAL.value

    def test_update_decision_rejected_from_evaluating_maps_to_rejected(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.REJECTED.value)
        mock_communications_svc = MagicMock()

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        decision = self._decision("REJECTED")
        result = service.update_document_decision(session_id, decision)

        assert result.status == SessionStatus.REJECTED.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.REJECTED.value
        # Rejected without offer_id → LOG session_failed (not offer_approved).
        mock_communications_svc.enqueue.assert_called_once_with(
            mock_session_svc.update_session.return_value,
            MessageTemplate.SESSION_FAILED,
            event_key=decision.decision_id,
            channel=MessageChannel.LOG,
            context={
                "session_id": str(session_id),
                "message": "Offer ID not found",
            },
        )

    def test_rejected_with_offer_id_enqueues_offer_declined_without_link(self, session_id: UUID) -> None:
        offer_id = str(uuid4())
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.REJECTED.value)
        mock_communications_svc = MagicMock()
        decision = self._decision("REJECTED", decision={"offer_id": offer_id, "offer_category": "Bureau"})

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        mock_communications_svc.enqueue.assert_called_once()
        assert mock_communications_svc.enqueue.call_args.args[1] == MessageTemplate.OFFER_DECLINED
        context = mock_communications_svc.enqueue.call_args.kwargs["context"]
        assert context["offer_id"] == offer_id
        assert "link" in context

    def test_update_decision_rejected_from_evaluating_partial_maps_to_rejected_partial(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING_PARTIAL.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.REJECTED_PARTIAL.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        result = service.update_document_decision(session_id, self._decision("REJECTED"))

        assert result.status == SessionStatus.REJECTED_PARTIAL.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.REJECTED_PARTIAL.value

    def test_update_decision_pending_review(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.PENDING_REVIEW.value)
        mock_communications_svc = MagicMock()

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        decision = self._decision("PENDING_CLASSIFICATION_REVIEW")
        result = service.update_document_decision(session_id, decision)

        assert result.status == SessionStatus.PENDING_REVIEW.value
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.PENDING_REVIEW.value

        mock_communications_svc.enqueue.assert_called_once_with(
            mock_session_svc.update_session.return_value,
            MessageTemplate.PENDING_REVIEW,
            event_key=decision.decision_id,
            channel=MessageChannel.WHATSAPP,
            context={
                "session_id": str(session_id),
                "message": "Application under review",
            },
        )

    def test_update_decision_missing_merchant_id_raises(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(
            session_id, SessionStatus.COMPLETED.value, merchant_id=None
        )

        service = WebhooksService(mock_session_svc, MagicMock())
        with pytest.raises(OrchestratorServiceError, match="Merchant ID not found"):
            service.update_document_decision(session_id, self._decision("INCLUDED"))

    def test_missing_merchant_id_skips_enqueue_on_failed_status(self, session_id: UUID) -> None:
        current = MagicMock()
        current.status = SessionStatus.EVALUATING.value
        updated = self._updated(session_id, SessionStatus.FAILED.value, merchant_id=None)

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = updated
        mock_communications_svc = MagicMock()

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        with pytest.raises(OrchestratorServiceError, match="Merchant ID not found"):
            service.update_document_decision(session_id, self._decision(None))

        mock_communications_svc.enqueue.assert_not_called()

    def test_update_decision_session_not_found(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = SessionNotFoundError("Session not found")

        service = WebhooksService(mock_session_svc, MagicMock())
        with pytest.raises(SessionNotFoundError):
            service.update_document_decision(session_id, self._decision("INCLUDED"))

    def test_failed_status_enqueues_soft_pending_review_on_whatsapp(self, session_id: UUID) -> None:
        """System/pipeline failure uses soft pending_review WhatsApp (never 'you failed')."""
        current = MagicMock()
        current.status = SessionStatus.EVALUATING.value
        updated = self._updated(session_id, SessionStatus.FAILED.value)

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = updated
        mock_communications_svc = MagicMock()

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        decision = self._decision(None)
        service.update_document_decision(session_id, decision)

        mock_communications_svc.enqueue.assert_called_once_with(
            updated,
            MessageTemplate.PENDING_REVIEW,
            event_key=decision.decision_id,
            channel=MessageChannel.WHATSAPP,
            context={
                "session_id": str(session_id),
                "message": "Application under review",
            },
        )

    def test_completed_status_enqueues_offer_approved(self, session_id: UUID) -> None:
        current = MagicMock()
        current.status = SessionStatus.EVALUATING.value
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()
        offer_id = str(uuid4())
        decision = self._decision("INCLUDED", decision={"offer_id": offer_id, "offer_category": "loan"})

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        mock_communications_svc.enqueue.assert_called_once()
        assert mock_communications_svc.enqueue.call_args.args[1] == MessageTemplate.OFFER_APPROVED

    def test_subject_to_financial_data_enqueues_matching_template(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()
        decision = self._decision(
            "INCLUDED",
            decision={
                "offer_id": str(uuid4()),
                "offer_category": "Subject to - Financial Data",
                "final_offer_rounded": 25000,
            },
        )

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        assert mock_communications_svc.enqueue.call_args.args[1] == MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA
        assert mock_communications_svc.enqueue.call_args.kwargs["context"]["amount"] == "R25000"

    def test_subject_to_underwriting_enqueues_matching_template(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()
        decision = self._decision(
            "INCLUDED",
            decision={"offer_id": str(uuid4()), "offer_category": "Subject to - Underwriting"},
        )

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        assert mock_communications_svc.enqueue.call_args.args[1] == MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING

    def test_completed_without_offer_id_enqueues_session_failed_log(self, session_id: UUID) -> None:
        current = MagicMock()
        current.status = SessionStatus.EVALUATING.value
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()
        decision = self._decision("INCLUDED")  # default decision has no offer_id

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        mock_communications_svc.enqueue.assert_called_once()
        assert mock_communications_svc.enqueue.call_args.args[1] == MessageTemplate.SESSION_FAILED
        assert mock_communications_svc.enqueue.call_args.kwargs["channel"] == MessageChannel.LOG

    def test_declined_category_enqueues_offer_declined(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()
        decision = self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "Declined"})

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        assert mock_communications_svc.enqueue.call_args.args[1] == MessageTemplate.OFFER_DECLINED
        context = mock_communications_svc.enqueue.call_args.kwargs["context"]
        assert context["link"].endswith(f"/{decision.decision['offer_id']}")

    def test_salesforce_session_uses_log_channel_for_offer(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(
            session_id,
            SessionStatus.COMPLETED.value,
            session_type=SessionType.SALESFORCE.value,
        )
        mock_communications_svc = MagicMock()
        decision = self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"})

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        service.update_document_decision(session_id, decision)

        assert mock_communications_svc.enqueue.call_args.kwargs["channel"] == MessageChannel.LOG

    def test_update_decision_missing_outcome_maps_to_failed(self, session_id: UUID) -> None:
        current = MagicMock()
        current.status = SessionStatus.EVALUATING.value

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.FAILED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(session_id, self._decision(None))

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["status"] == SessionStatus.FAILED.value

    def test_update_decision_persists_review_payload(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.PENDING_REVIEW.value)

        review = {"content_version_id": str(uuid4()), "content_version_type": "pdf"}

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(
            session_id,
            self._decision("PENDING_CLASSIFICATION_REVIEW"),
            review,
        )

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["review"] == review

    def test_update_decision_merges_databricks_cases_into_existing(self, session_id: UUID) -> None:
        existing = {"006CASE": "Business Info Supplied", "008CASE": "Bank Statements Submitted"}
        incoming = {"008CASE": "Invalid Bank Statements Submitted", "009CASE": "Insufficient Bank Statements"}
        current = MagicMock(status=SessionStatus.EVALUATING.value, cases=dict(existing))
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
            None,
            incoming,
        )

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["cases"] == {
            "006CASE": "Business Info Supplied",
            "008CASE": "Invalid Bank Statements Submitted",
            "009CASE": "Insufficient Bank Statements",
        }

    def test_update_decision_writes_databricks_cases_when_session_has_none(self, session_id: UUID) -> None:
        incoming = {"008CASE": "Invalid Bank Statements Submitted"}
        current = MagicMock(status=SessionStatus.EVALUATING.value, cases=None)
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
            cases=incoming,
        )

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["cases"] == incoming

    def test_update_decision_does_not_rewrite_cases_when_databricks_omits_them(self, session_id: UUID) -> None:
        current = MagicMock(status=SessionStatus.EVALUATING.value, cases={"006CASE": "Business Info Supplied"})
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["cases"] is None

    def test_update_decision_does_not_rewrite_cases_when_databricks_sends_empty(self, session_id: UUID) -> None:
        current = MagicMock(status=SessionStatus.EVALUATING.value, cases={"006CASE": "Business Info Supplied"})
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = current
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)

        service = WebhooksService(mock_session_svc, MagicMock())
        service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
            cases={},
        )

        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["cases"] is None

    def test_update_decision_wraps_unexpected_errors(self, session_id: UUID) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = RuntimeError("boom")

        service = WebhooksService(mock_session_svc, MagicMock())
        with pytest.raises(OrchestratorServiceError, match="Failed to update session decision"):
            service.update_document_decision(session_id, self._decision("INCLUDED"))

    def test_update_decision_skips_enqueue_when_communications_disabled(
        self, session_id: UUID, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("app.services.webhooks.app_secrets.is_communications_enabled", False)
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = MagicMock(status=SessionStatus.EVALUATING.value)
        mock_session_svc.update_session.return_value = self._updated(session_id, SessionStatus.COMPLETED.value)
        mock_communications_svc = MagicMock()

        service = WebhooksService(mock_session_svc, mock_communications_svc)
        result = service.update_document_decision(
            session_id,
            self._decision("INCLUDED", decision={"offer_id": str(uuid4()), "offer_category": "loan"}),
        )

        assert result.status == SessionStatus.COMPLETED.value
        mock_communications_svc.enqueue.assert_not_called()

    def test_send_communications_warns_for_unmapped_status(self, session_id: UUID) -> None:
        session = self._updated(session_id, SessionStatus.EVALUATING.value)
        mock_communications_svc = MagicMock()
        service = WebhooksService(MagicMock(), mock_communications_svc)

        service.send_communications(session, self._decision("INCLUDED"))

        mock_communications_svc.enqueue.assert_not_called()

    def test_resolve_offer_communications_without_decision_payload(self, session_id: UUID) -> None:
        session = self._updated(session_id, SessionStatus.COMPLETED.value)
        service = WebhooksService(MagicMock(), MagicMock())
        decision = self._decision("INCLUDED", decision={})

        result = service.resolve_offer_communications(session, decision)

        assert result.template == MessageTemplate.SESSION_FAILED
        assert result.channel == MessageChannel.LOG
        assert result.context["message"] == "Decision not found"
