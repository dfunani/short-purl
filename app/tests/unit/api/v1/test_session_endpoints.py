"""Unit tests for v1 session endpoints.

v1 is the non-regressed surface. It exposes:
- POST /sessions (create)
- GET /sessions/{id} (read)
- GET /sessions/{id}/documents (document status)
- GET /sessions/{id}/status (status summary)

Note: the v1 offer endpoint was removed; offer retrieval now lives in v2.

Services are injected via ``Depends(get_session_service)``, so these tests swap
the factory dependency with a mock through the ``override_service`` fixture.
"""

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.factories import get_session_service
from app.mapping.models.requests.sessions import CreateSessionRequest
from app.mapping.models.responses.sessions import (
    DocumentsStatusResponse,
    SessionResponse,
    SessionStatusSummaryResponse,
)
from app.mapping.types import SessionStatus, SessionType
from app.tests.conftest import (
    TEST_SALESFORCE_APPLICATION_ID,
    TEST_SALESFORCE_MERCHANT_ID,
    build_v1_salesforce_session_response,
)
from app.utils.exceptions import SessionNotFoundError, SessionServiceError


@pytest.mark.unit
class TestV1SalesforceSessionEndpoints:
    """v1 session endpoints — Salesforce back-office journey (`session_type: salesforce`)."""

    @pytest.fixture
    def session_id(self) -> UUID:
        """Generate a test UUID"""
        return uuid4()

    @pytest.fixture
    def session_create_data(self) -> CreateSessionRequest:
        """Salesforce-style create session payload."""
        return CreateSessionRequest(
            partner_id=uuid4(),
            merchant_id=TEST_SALESFORCE_MERCHANT_ID,
            application_id=TEST_SALESFORCE_APPLICATION_ID,
            session_type=SessionType.SALESFORCE,
            opportunity_id="006TESTOPPORTUNITY",
        )

    @pytest.fixture
    def mock_session_response(self, session_id: UUID, session_create_data: CreateSessionRequest) -> SessionResponse:
        """Mock Salesforce session response"""
        response = build_v1_salesforce_session_response(
            session_id=session_id,
            partner_id=session_create_data.partner_id,
            status=SessionStatus.CREATED.value,
        )
        return response

    def test_create_session_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_create_data: CreateSessionRequest,
        mock_session_response: SessionResponse,
    ) -> None:
        """Test successful session creation"""
        mock_service = MagicMock()
        mock_service.create_session.return_value = mock_session_response
        override_service(get_session_service, mock_service)

        response = client.post(
            "/orchestrator/api/v1/sessions",
            json=session_create_data.model_dump(mode="json"),
        )

        assert response.status_code == 201
        data = response.json()
        assert "session_id" in data
        assert data["partner_id"] == str(session_create_data.partner_id)
        assert data["merchant_id"] == session_create_data.merchant_id
        assert data["application_id"] == session_create_data.application_id
        assert data["session_type"] == SessionType.SALESFORCE.value
        assert data["status"] == SessionStatus.CREATED.value
        assert data["decision"] is None
        assert data["uploads"] == 0
        assert data["responses"] == 0
        assert data["data"] == {"uploads": [], "responses": []}
        mock_service.create_session.assert_called_once()

    def test_create_session_missing_required_fields(self, client: TestClient) -> None:
        """Test session creation with missing required fields"""
        invalid_data = {"partner_id": str(uuid4())}

        response = client.post("/orchestrator/api/v1/sessions", json=invalid_data)

        assert response.status_code == 422

    def test_get_session_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        mock_session_response: SessionResponse,
    ) -> None:
        """Test successful session retrieval"""
        mock_service = MagicMock()
        mock_service.get_session.return_value = mock_session_response
        override_service(get_session_service, mock_service)

        response = client.get(f"/orchestrator/api/v1/sessions/{session_id}")

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["partner_id"] == str(mock_session_response.partner_id)
        assert data["merchant_id"] == mock_session_response.merchant_id
        assert data["application_id"] == mock_session_response.application_id
        assert data["session_type"] == mock_session_response.session_type
        assert data["status"] == mock_session_response.status
        mock_service.get_session.assert_called_once_with(session_id)

    def test_get_session_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """Test retrieving non-existent session"""
        mock_service = MagicMock()
        mock_service.get_session.side_effect = SessionNotFoundError(f"Session not found for session {session_id}")
        override_service(get_session_service, mock_service)

        response = client.get(f"/orchestrator/api/v1/sessions/{session_id}")

        assert response.status_code == 404
        data = response.json()
        assert data["error"] == "SessionNotFoundError"
        assert "not found" in data["message"].lower()
        mock_service.get_session.assert_called_once_with(session_id)

    def test_get_session_documents_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """Test successful document status retrieval"""
        mock_service = MagicMock()
        mock_service.get_session_documents.return_value = DocumentsStatusResponse(
            session_id=session_id,
            uploads={"total": 0, "data": []},
            responses={"total": 0, "data": []},
        )
        override_service(get_session_service, mock_service)

        response = client.get(f"/orchestrator/api/v1/sessions/{session_id}/documents")

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert data["uploads"]["total"] == 0
        assert data["uploads"]["data"] == []
        assert data["responses"]["total"] == 0
        assert data["responses"]["data"] == []
        mock_service.get_session_documents.assert_called_once_with(session_id)

    def test_get_session_documents_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """Test document status retrieval for non-existent session"""
        mock_service = MagicMock()
        mock_service.get_session_documents.side_effect = SessionNotFoundError(
            f"Session not found for session {session_id}"
        )
        override_service(get_session_service, mock_service)

        response = client.get(f"/orchestrator/api/v1/sessions/{session_id}/documents")

        assert response.status_code == 404
        data = response.json()
        assert data["error"] == "SessionNotFoundError"
        assert "not found" in data["message"].lower()
        mock_service.get_session_documents.assert_called_once_with(session_id)

    def test_get_session_status_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """Test successful status summary retrieval"""
        mock_service = MagicMock()
        mock_service.get_session_status.return_value = SessionStatusSummaryResponse(
            session_id=session_id,
            status=SessionStatus.CREATED.value,
            documents={"uploaded": 0, "processed": 0},
            decision=None,
            offer=None,
        )
        override_service(get_session_service, mock_service)

        response = client.get(f"/orchestrator/api/v1/sessions/{session_id}/status")

        assert response.status_code == 200
        data = response.json()
        assert data["session_id"] == str(session_id)
        assert "status" in data
        assert data["documents"]["uploaded"] == 0
        assert data["documents"]["processed"] == 0
        assert data["status"] == SessionStatus.CREATED.value
        mock_service.get_session_status.assert_called_once_with(session_id)

    def test_get_session_status_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """Test status summary retrieval for non-existent session"""
        mock_service = MagicMock()
        mock_service.get_session_status.side_effect = SessionNotFoundError(
            f"Session not found for session {session_id}"
        )
        override_service(get_session_service, mock_service)

        response = client.get(f"/orchestrator/api/v1/sessions/{session_id}/status")

        assert response.status_code == 404
        data = response.json()
        assert data["error"] == "SessionNotFoundError"
        assert "not found" in data["message"].lower()
        mock_service.get_session_status.assert_called_once_with(session_id)

    def test_create_session_service_error(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_create_data: CreateSessionRequest,
    ) -> None:
        """Test endpoint error handling when service fails"""
        mock_service = MagicMock()
        mock_service.create_session.side_effect = SessionServiceError("Service error")
        override_service(get_session_service, mock_service)

        response = client.post(
            "/orchestrator/api/v1/sessions",
            json=session_create_data.model_dump(mode="json"),
        )

        assert response.status_code == 500
        data = response.json()
        assert data["error"] == "SessionServiceError"
        assert "Service error" in data["message"]
