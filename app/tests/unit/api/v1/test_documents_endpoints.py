"""Unit tests for v1 document endpoints.

v1 exposes:
- POST /documents/{session_id} (async upload of multiple documents)
- POST /documents/{session_id}/document (sync upload of a single document)

Note: the presigned-url endpoint was removed from v1; it now lives in v2.

Services are injected via ``Depends(...)`` factories, so these tests swap the
factory dependencies with mocks through the ``override_service`` fixture.
"""

import random
from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.factories import (
    get_doc_to_data_service,
    get_documents_service,
    get_lambda_service,
    get_session_service,
)
from app.mapping.models.documents import CreateDocumentsData
from app.mapping.models.requests.documents import UploadDocumentsRequest
from app.tests.conftest import build_v2_session_response


@pytest.mark.unit
class TestDocumentsEndpoints:
    """Test class for v1 document endpoints"""

    @pytest.fixture
    def session_id(self) -> UUID:
        """Generate a test UUID"""
        return uuid4()

    @pytest.fixture(autouse=True)
    def mock_session_service(
        self, override_service: Callable[[Callable[..., Any], Any], Any]
    ) -> MagicMock:
        """Sync upload checks OTP before Doc-to-Data; default to a verified session."""
        mock = MagicMock()
        mock.get_session.return_value = build_v2_session_response(otp=True)
        override_service(get_session_service, mock)
        return mock

    @pytest.fixture
    def upload_documents_request(self) -> list[UploadDocumentsRequest]:
        """Sample data for uploading documents"""
        return [
            UploadDocumentsRequest(
                filename="test.pdf",
                presigned_url="https://s3.example.com/test.pdf",
                password=None,
                metadata={},
                provider_name=random.choice(["spike", "truid"]),
            )
        ]

    @pytest.fixture
    def create_documents_response(
        self, session_id: UUID, random_provider_name: str
    ) -> list[CreateDocumentsData]:
        """Mock response for document creation"""
        return [
            CreateDocumentsData(
                document_id=str(uuid4()),
                filename="test.pdf",
                presigned_url="https://s3.example.com/test.pdf",
                status="submitted",
                password=None,
                metadata={},
                provider_name=random_provider_name,
            )
        ]

    def test_upload_documents_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        upload_documents_request: list[UploadDocumentsRequest],
        create_documents_response: list[CreateDocumentsData],
    ) -> None:
        """Test successful document upload triggers async processing"""
        mock_documents_service = MagicMock()
        mock_documents_service.handle_document_uploads.return_value = (
            create_documents_response
        )
        override_service(get_documents_service, mock_documents_service)

        mock_lambda_service = MagicMock()
        override_service(get_lambda_service, mock_lambda_service)

        response = client.post(
            f"/orchestrator/api/v1/documents/{session_id}",
            json=[doc.model_dump(mode="json") for doc in upload_documents_request],
        )

        assert response.status_code == 201
        data: list[Any] = response.json()
        assert isinstance(data, list)
        assert len(data) == 1
        assert data[0]["filename"] == "test.pdf"
        mock_documents_service.handle_document_uploads.assert_called_once()
        mock_lambda_service.invoke_lambda_function_async.assert_called_once()

    def test_upload_document_success(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """Test successful single document upload"""
        from app.mapping.models.responses.integrations import DocToDataResponse

        mock_doc_to_data_service = MagicMock()
        mock_doc_to_data_service.upload_document.return_value = DocToDataResponse(
            document_id=str(uuid4()),
            status="submitted",
            s3_key="test.pdf",
            callback_uri="https://s3.example.com/test.pdf",
            provider_name=random_provider_name,
        )
        override_service(get_doc_to_data_service, mock_doc_to_data_service)

        mock_documents_service = MagicMock()
        mock_documents_service.handle_document_upload.return_value = (
            CreateDocumentsData(
                document_id=str(uuid4()),
                filename="test.pdf",
                presigned_url="https://s3.example.com/test.pdf",
                status="submitted",
                password=None,
                metadata={},
                provider_name=random_provider_name,
            )
        )
        override_service(get_documents_service, mock_documents_service)

        request_data = {
            "filename": "test.pdf",
            "presigned_url": "https://s3.example.com/test.pdf",
            "password": None,
            "metadata": None,
            "provider_name": random_provider_name,
        }

        response = client.post(
            f"/orchestrator/api/v1/documents/{session_id}/document",
            json=request_data,
        )

        assert response.status_code == 201
        data = response.json()
        assert data["filename"] == "test.pdf"
        assert data["status"] == "submitted"
        mock_doc_to_data_service.upload_document.assert_called_once()
        mock_documents_service.handle_document_upload.assert_called_once()

    def test_upload_document_requires_verified_otp(
        self,
        client: TestClient,
        override_service: Callable[[Callable[..., Any], Any], Any],
        mock_session_service: MagicMock,
        session_id: UUID,
        random_provider_name: str,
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
            f"/orchestrator/api/v1/documents/{session_id}/document",
            json={
                "filename": "test.pdf",
                "presigned_url": "https://s3.example.com/test.pdf",
                "password": None,
                "metadata": None,
                "provider_name": random_provider_name,
            },
        )

        assert response.status_code == 403
        mock_doc_to_data_service.upload_document.assert_not_called()
        mock_documents_service.handle_document_upload.assert_not_called()
