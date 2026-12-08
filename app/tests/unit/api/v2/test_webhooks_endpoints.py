"""Unit tests for v2 webhook endpoints.

v2 exposes:
- POST /webhooks/doc-to-data/{session_id}
- POST /webhooks/databricks/{session_id} (DatabricksWebhookRequest with optional review)

Services are injected via ``Depends(...)`` factories, so these tests swap the
factory dependencies with mocks through the ``override_service`` fixture.
"""

import random
from collections.abc import Callable
from datetime import datetime
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.factories import get_webhooks_service
from app.mapping.models.requests.integrations import (
    DatabricksDecision,
    DatabricksWebhookRequest,
    DocToDataWebhookRequest,
)
from app.mapping.models.responses.webhooks import (
    DatabricksWebhookResponse,
    DocToDataWebhookResponse,
)
from app.mapping.types import SessionStatus
from app.tests.conftest import TEST_CELLPHONE


@pytest.mark.unit
class TestV2WebhooksEndpoints:
    """Test class for v2 webhook endpoints"""

    @pytest.fixture
    def session_id(self) -> UUID:
        """Generate a test UUID"""
        return uuid4()

    @pytest.fixture
    def doc_to_data_request(self) -> DocToDataWebhookRequest:
        """Sample Doc-to-Data webhook request"""
        document_id = str(uuid4())
        return DocToDataWebhookRequest(
            event_type="callback",
            document_id=document_id,
            filename="test.pdf",
            status="completed",
            s3_bucket="test.pdf",
            s3_key=f"doc/provider/{document_id}/test.pdf",
            ocr_result_s3_key="test.pdf",
            error_message=None,
            timestamp=datetime.now().isoformat(),
            provider_name=random.choice(["spike", "truid"]),
        )

    @pytest.fixture
    def databricks_webhook_request(self) -> DatabricksWebhookRequest:
        """Sample Databricks webhook request (v2 posts envelope with optional review)."""
        return DatabricksWebhookRequest(
            decision=DatabricksDecision(
                decision_id=str(uuid4()),
                decision={"offer_id": str(uuid4()), "offer_category": "loan"},
                outcome="INCLUDED",
            ),
            review=None,
        )

    def test_doc_to_data_webhook_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        """v2 doc-to-data webhook simply persists the response."""
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_response.return_value = DocToDataWebhookResponse(
            session_id=session_id,
            message="Document response updated",
            uploads=2,
            responses=1,
            opportunity_id="006TESTOPPORTUNITY",
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        response = client.post(
            f"/orchestrator/api/v2/webhooks/doc-to-data/{session_id}",
            json=doc_to_data_request.model_dump(mode="json"),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["message"] == "Document response updated"
        mock_webhooks_service.update_document_response.assert_called_once()

    def test_databricks_webhook_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        databricks_webhook_request: DatabricksWebhookRequest,
    ) -> None:
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_decision.return_value = DatabricksWebhookResponse(
            session_id=session_id,
            message="Document decision updated",
            partner_id=uuid4(),
            merchant_id="test",
            application_id=TEST_CELLPHONE,
            status=SessionStatus.COMPLETED.value,
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        response = client.post(
            f"/orchestrator/api/v2/webhooks/databricks/{session_id}",
            json=databricks_webhook_request.model_dump(mode="json"),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["message"] == "Document decision updated"
        mock_webhooks_service.update_document_decision.assert_called_once()
        called_args = mock_webhooks_service.update_document_decision.call_args.args
        assert called_args[0] == session_id
        assert called_args[1].model_dump(mode="json") == databricks_webhook_request.decision.model_dump(mode="json")
        assert called_args[2] is None

    def test_databricks_webhook_forwards_review(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        review = {"content_version_id": str(uuid4()), "content_version_type": "pdf"}
        request = DatabricksWebhookRequest(
            decision=DatabricksDecision(
                decision_id=str(uuid4()),
                decision={"score": 0.5},
                outcome="PENDING_CLASSIFICATION_REVIEW",
            ),
            review=review,
        )
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_decision.return_value = DatabricksWebhookResponse(
            session_id=session_id,
            message="Document decision updated",
            partner_id=uuid4(),
            merchant_id="test",
            application_id=TEST_CELLPHONE,
            status=SessionStatus.PENDING_REVIEW.value,
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        response = client.post(
            f"/orchestrator/api/v2/webhooks/databricks/{session_id}",
            json=request.model_dump(mode="json"),
        )

        assert response.status_code == 200
        mock_webhooks_service.update_document_decision.assert_called_once()
        called_args = mock_webhooks_service.update_document_decision.call_args.args
        assert called_args[0] == session_id
        assert called_args[1].model_dump(mode="json") == request.decision.model_dump(mode="json")
        assert called_args[2] == review
        assert called_args[3] is None

    def test_databricks_webhook_forwards_cases(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        cases = {"008CASE": "Bank Statements Submitted"}
        request = DatabricksWebhookRequest(
            decision=DatabricksDecision(
                decision_id=str(uuid4()),
                decision={"offer_id": str(uuid4()), "offer_category": "loan"},
                outcome="INCLUDED",
            ),
            cases=cases,
        )
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_decision.return_value = DatabricksWebhookResponse(
            session_id=session_id,
            message="Document decision updated",
            partner_id=uuid4(),
            merchant_id="test",
            application_id=TEST_CELLPHONE,
            status=SessionStatus.COMPLETED.value,
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        response = client.post(
            f"/orchestrator/api/v2/webhooks/databricks/{session_id}",
            json=request.model_dump(mode="json"),
        )

        assert response.status_code == 200
        called_args = mock_webhooks_service.update_document_decision.call_args.args
        assert called_args[3] == cases
