"""Unit tests for v1 webhook endpoints.

v1 exposes:
- POST /webhooks/doc-to-data/{session_id}
- POST /webhooks/databricks/{session_id}

The doc-to-data handler only triggers downstream evaluation (async lambda) once
every uploaded document has a response (responses >= uploads).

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

from app.factories import get_lambda_service, get_webhooks_service
from app.mapping.models.requests.integrations import (
    DatabricksDecision,
    DocToDataWebhookRequest,
)
from app.mapping.models.responses.webhooks import (
    DatabricksWebhookResponse,
    DocToDataWebhookResponse,
)
from app.mapping.types import SessionStatus
from app.tests.conftest import TEST_CELLPHONE


@pytest.mark.unit
class TestWebhooksEndpoints:
    """Test class for v1 webhook endpoints"""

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
    def databricks_decision(self) -> DatabricksDecision:
        """Sample Databricks decision body (v1 posts DatabricksDecision directly)."""
        return DatabricksDecision(
            decision_id=str(uuid4()),
            decision={"offer_id": str(uuid4()), "offer_category": "loan"},
            outcome="INCLUDED",
        )

    def test_doc_to_data_webhook_all_processed_triggers_lambda(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        """When all documents are processed (responses >= uploads), async eval is triggered."""
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_response.return_value = DocToDataWebhookResponse(
            session_id=session_id,
            message="Document response updated",
            uploads=5,
            responses=5,
            opportunity_id="006TESTOPPORTUNITY",
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        mock_lambda_service = MagicMock()
        override_service(get_lambda_service, mock_lambda_service)

        response = client.post(
            f"/orchestrator/api/v1/webhooks/doc-to-data/{session_id}",
            json=doc_to_data_request.model_dump(mode="json"),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["message"] == "Document response updated"
        mock_webhooks_service.update_document_response.assert_called_once()
        mock_lambda_service.invoke_lambda_function_async.assert_called_once()

    def test_doc_to_data_webhook_not_all_processed_skips_lambda(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        doc_to_data_request: DocToDataWebhookRequest,
    ) -> None:
        """When not all documents are processed (responses < uploads), no async eval."""
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_response.return_value = DocToDataWebhookResponse(
            session_id=session_id,
            message="Document response updated",
            uploads=5,
            responses=3,
            opportunity_id="006TESTOPPORTUNITY",
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        mock_lambda_service = MagicMock()
        override_service(get_lambda_service, mock_lambda_service)

        response = client.post(
            f"/orchestrator/api/v1/webhooks/doc-to-data/{session_id}",
            json=doc_to_data_request.model_dump(mode="json"),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["message"] == "Document response updated"
        mock_webhooks_service.update_document_response.assert_called_once()
        mock_lambda_service.invoke_lambda_function_async.assert_not_called()

    def test_databricks_webhook_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        databricks_decision: DatabricksDecision,
    ) -> None:
        """Test successful Databricks webhook"""
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_decision.return_value = DatabricksWebhookResponse(
            session_id=session_id,
            message="Document decision updated",
            partner_id=uuid4(),
            merchant_id="test",
            application_id=TEST_CELLPHONE,
            status=SessionStatus.APPROVED.value,
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        response = client.post(
            f"/orchestrator/api/v1/webhooks/databricks/{session_id}",
            json=databricks_decision.model_dump(mode="json"),
        )

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["message"] == "Document decision updated"
        mock_webhooks_service.update_document_decision.assert_called_once()
        called_decision = mock_webhooks_service.update_document_decision.call_args.args[1]
        assert called_decision.decision_id == databricks_decision.decision_id

    @pytest.mark.parametrize(
        "decision_status",
        [SessionStatus.COMPLETED.value, SessionStatus.COMPLETED_PARTIAL.value],
    )
    def test_databricks_webhook_completed_does_not_invoke_offer_lambda(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        databricks_decision: DatabricksDecision,
        decision_status: str,
    ) -> None:
        mock_webhooks_service = MagicMock()
        mock_webhooks_service.update_document_decision.return_value = DatabricksWebhookResponse(
            session_id=session_id,
            message="Document decision updated",
            partner_id=uuid4(),
            merchant_id="test",
            application_id=TEST_CELLPHONE,
            status=decision_status,
        )
        override_service(get_webhooks_service, mock_webhooks_service)

        mock_lambda_service = MagicMock()
        override_service(get_lambda_service, mock_lambda_service)

        response = client.post(
            f"/orchestrator/api/v1/webhooks/databricks/{session_id}",
            json=databricks_decision.model_dump(mode="json"),
        )

        assert response.status_code == 200
        mock_lambda_service.invoke_lambda_function_async.assert_not_called()

    def test_databricks_webhook_pending_review_skips_offer_lambda(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        databricks_decision: DatabricksDecision,
    ) -> None:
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

        mock_lambda_service = MagicMock()
        override_service(get_lambda_service, mock_lambda_service)

        response = client.post(
            f"/orchestrator/api/v1/webhooks/databricks/{session_id}",
            json=databricks_decision.model_dump(mode="json"),
        )

        assert response.status_code == 200
        mock_lambda_service.invoke_lambda_function_async.assert_not_called()
