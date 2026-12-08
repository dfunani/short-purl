"""Unit tests for v2 document endpoints.

v2 exposes:
- POST /documents/{session_id}/presigned-url (generate presigned URL via Doc-to-Data)

Services are injected via ``Depends(...)`` factories, so these tests swap the
factory dependencies with mocks through the ``override_service`` fixture.
"""

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.factories import (
    get_doc_to_data_service,
    get_documents_service,
    get_session_service,
)
from app.mapping.models.documents import CreateDocumentsData
from app.tests.conftest import build_v2_session_response
from app.utils.exceptions import DocumentNotFoundError, SessionUpdateError


@pytest.mark.unit
class TestV2DocumentsEndpoints:
    """Test class for v2 document endpoints"""

    @pytest.fixture
    def session_id(self) -> UUID:
        """Generate a test UUID"""
        return uuid4()

    @pytest.fixture(autouse=True)
    def mock_session_service(
        self, override_service: Callable[[Callable[..., Any], Any], Any]
    ) -> MagicMock:
        """Presigned URLs need an OTP-verified session; default to one."""
        mock = MagicMock()
        mock.get_session.return_value = build_v2_session_response(otp=True)
        override_service(get_session_service, mock)
        return mock

    def test_generate_document_presigned_url_requires_verified_otp(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        mock_session_service: MagicMock,
        session_id: UUID,
    ) -> None:
        """Unverified sessions are rejected before Doc-to-Data (OCR) is called."""
        mock_session_service.get_session.return_value = build_v2_session_response(
            session_id=session_id, otp=False
        )
        mock_doc_to_data_service = MagicMock()
        override_service(get_doc_to_data_service, mock_doc_to_data_service)
        mock_documents_service = MagicMock()
        override_service(get_documents_service, mock_documents_service)

        response = client.post(
            f"/orchestrator/api/v2/documents/{session_id}/presigned-url",
            json={"filename": "test.pdf", "password": None},
        )

        assert response.status_code == 403
        mock_doc_to_data_service.get_presigned_url.assert_not_called()
        mock_documents_service.handle_document_upload.assert_not_called()

    def test_generate_document_presigned_url_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """Test successful presigned URL generation"""
        from app.mapping.models.responses.integrations import (
            DocToDataPresignedUrlResponse,
        )

        document_id = str(uuid4())
        presigned_url = "https://s3.example.com/presigned-url"

        mock_doc_to_data_service = MagicMock()
        mock_doc_to_data_service.get_presigned_url.return_value = (
            DocToDataPresignedUrlResponse(
                document_id=document_id,
                status="submitted",
                upload_url=presigned_url,
                upload_method="PUT",
                content_type="application/pdf",
                s3_key="test.pdf",
                callback_uri="https://s3.example.com/test.pdf",
                provider_name=random_provider_name,
            )
        )
        override_service(get_doc_to_data_service, mock_doc_to_data_service)

        mock_documents_service = MagicMock()
        mock_documents_service.handle_document_upload.return_value = (
            CreateDocumentsData(
                document_id=document_id,
                filename="test.pdf",
                presigned_url=presigned_url,
                status="submitted",
                provider_name=random_provider_name,
            )
        )
        override_service(get_documents_service, mock_documents_service)

        request_data = {
            "filename": "test.pdf",
            "password": None,
            "metadata": None,
            "provider_name": random_provider_name,
        }

        response = client.post(
            f"/orchestrator/api/v2/documents/{session_id}/presigned-url",
            json=request_data,
        )

        assert response.status_code == 201
        data = response.json()
        assert data["filename"] == "test.pdf"
        assert data["presigned_url"] == presigned_url
        assert data["status"] == "submitted"
        mock_doc_to_data_service.get_presigned_url.assert_called_once()
        mock_documents_service.handle_document_upload.assert_called_once()

    def test_generate_document_presigned_url_failure_no_upload_url(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """Test presigned URL generation failure when upload_url is empty"""
        from app.mapping.models.responses.integrations import (
            DocToDataPresignedUrlResponse,
        )

        mock_doc_to_data_service = MagicMock()
        mock_doc_to_data_service.get_presigned_url.return_value = (
            DocToDataPresignedUrlResponse(
                document_id=str(uuid4()),
                status="submitted",
                upload_url="",
                upload_method="PUT",
                content_type="application/pdf",
                s3_key="",
                callback_uri="",
                provider_name=random_provider_name,
            )
        )
        override_service(get_doc_to_data_service, mock_doc_to_data_service)

        mock_documents_service = MagicMock()
        override_service(get_documents_service, mock_documents_service)

        request_data = {
            "filename": "test.pdf",
            "password": None,
        }

        response = client.post(
            f"/orchestrator/api/v2/documents/{session_id}/presigned-url",
            json=request_data,
        )

        # OrchestratorServiceError surfaces via its handler (status 500 by default).
        assert response.status_code == 500
        data = response.json()
        assert "error" in data
        assert "Failed to generate presigned URL" in data["message"]
        mock_documents_service.handle_document_upload.assert_not_called()

    def test_delete_document_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """DELETE returns 204 and calls delete_document on the service."""
        document_id = uuid4()
        mock_documents_service = MagicMock()
        override_service(get_documents_service, mock_documents_service)

        response = client.delete(
            f"/orchestrator/api/v2/documents/{session_id}/{document_id}"
        )

        assert response.status_code == 204
        assert response.content == b""
        mock_documents_service.delete_document.assert_called_once_with(
            session_id, document_id
        )

    def test_delete_document_not_found(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """DELETE returns 404 when the document does not exist in the session."""
        document_id = uuid4()
        mock_documents_service = MagicMock()
        mock_documents_service.delete_document.side_effect = DocumentNotFoundError(
            f"Document {document_id} not found"
        )
        override_service(get_documents_service, mock_documents_service)

        response = client.delete(
            f"/orchestrator/api/v2/documents/{session_id}/{document_id}"
        )

        assert response.status_code == 404

    def test_delete_document_status_conflict(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """DELETE returns 409 when the session status blocks deletion."""
        document_id = uuid4()
        mock_documents_service = MagicMock()
        mock_documents_service.delete_document.side_effect = SessionUpdateError(
            "Document deletion not permitted when session status is 'evaluating'"
        )
        override_service(get_documents_service, mock_documents_service)

        response = client.delete(
            f"/orchestrator/api/v2/documents/{session_id}/{document_id}"
        )

        assert response.status_code == 409

    def test_delete_document_malformed_id_returns_422(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
    ) -> None:
        """DELETE returns 422 when document_id is not a valid UUID."""
        override_service(get_documents_service, MagicMock())

        response = client.delete(
            f"/orchestrator/api/v2/documents/{session_id}/not-a-uuid"
        )

        assert response.status_code == 422
