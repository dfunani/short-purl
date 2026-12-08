"""Unit tests for DocumentsService.

DocumentsService delegates persistence to an injected SessionService, so these
tests construct ``DocumentsService(mock_session_service)`` directly.

Covered methods:
- handle_document_uploads
- handle_document_upload
"""

from datetime import datetime
from typing import Any
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import pytest

from app.mapping.models.documents import CreateDocumentsData
from app.mapping.models.requests.documents import UploadDocumentsRequest
from app.mapping.types import SessionStatus
from app.services.documents import DocumentsService
from app.utils.exceptions import (
    DocumentNotFoundError,
    OrchestratorServiceError,
    SessionNotFoundError,
    SessionUpdateError,
)


def _session_with_data(data: dict[str, Any] | None = None) -> MagicMock:
    """A SessionResponse-like stub exposing a real ``data`` dict."""
    session = MagicMock()
    session.data = data if data is not None else {"uploads": [], "responses": []}
    return session


@pytest.mark.unit
class TestDocumentsService:
    """Test class for DocumentsService"""

    @pytest.fixture
    def session_id(self) -> UUID:
        """Generate a test UUID"""
        return uuid4()

    @pytest.fixture
    def upload_documents_request(self, random_provider_name: str) -> list[UploadDocumentsRequest]:
        """Sample data for uploading documents"""
        return [
            UploadDocumentsRequest(
                filename="test1.pdf",
                presigned_url="https://s3.example.com/test1.pdf",
                password=None,
                metadata={},
                provider_name=random_provider_name,
            ),
            UploadDocumentsRequest(
                filename="test2.pdf",
                presigned_url="https://s3.example.com/test2.pdf",
                password="password123",
                metadata={},
                provider_name=random_provider_name,
            ),
        ]

    def test_handle_document_uploads_success(
        self,
        session_id: UUID,
        upload_documents_request: list[UploadDocumentsRequest],
    ) -> None:
        """Test successful upload of multiple documents"""
        mock_session_svc = MagicMock()

        def get_session(_sid: UUID, lock: bool = False) -> MagicMock:
            return _session_with_data()

        mock_session_svc.get_session.side_effect = get_session
        mock_session_svc.update_session.return_value = _session_with_data()

        service = DocumentsService(mock_session_svc)
        result = service.handle_document_uploads(session_id, upload_documents_request)

        assert isinstance(result, list)
        assert len(result) == 2
        assert all(isinstance(doc, CreateDocumentsData) for doc in result)
        assert mock_session_svc.get_session.call_count == 2

    def test_handle_document_uploads_skips_failures(
        self,
        session_id: UUID,
        upload_documents_request: list[UploadDocumentsRequest],
    ) -> None:
        """A failure on one document does not abort the rest."""
        mock_session_svc = MagicMock()
        # First document fails (session not found), second succeeds.
        mock_session_svc.get_session.side_effect = [SessionNotFoundError("missing"), _session_with_data()]
        mock_session_svc.update_session.return_value = _session_with_data()

        service = DocumentsService(mock_session_svc)
        result = service.handle_document_uploads(session_id, upload_documents_request)

        assert len(result) == 1

    def test_handle_document_upload_success(
        self,
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """Test successful single document upload"""
        mock_session_svc = MagicMock()
        session = _session_with_data()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session

        document_data = CreateDocumentsData(
            filename="test.pdf",
            presigned_url="https://s3.example.com/test.pdf",
            status="received",
            provider_name=random_provider_name,
        )

        service = DocumentsService(mock_session_svc)
        result = service.handle_document_upload(session_id, document_data)

        assert isinstance(result, CreateDocumentsData)
        assert result.filename == "test.pdf"
        assert result.presigned_url == "https://s3.example.com/test.pdf"
        mock_session_svc.get_session.assert_called_once_with(session_id, lock=True)
        mock_session_svc.update_session.assert_called_once()

    def test_handle_document_upload_appends_to_existing(
        self,
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """A new upload is appended; uploads counter is passed to update_session."""
        existing = {
            "filename": "a.pdf",
            "presigned_url": "old",
            "status": "received",
            "created_at": "2020-01-01T00:00:00",
        }
        session = _session_with_data({"uploads": [existing], "responses": []})

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session

        document_data = CreateDocumentsData(
            filename="a.pdf",
            presigned_url="https://new",
            status="submitted",
            document_id="new-doc-id",
            provider_name=random_provider_name,
        )

        service = DocumentsService(mock_session_svc)
        service.handle_document_upload(session_id, document_data)

        uploads = session.data["uploads"]
        assert len(uploads) == 2
        assert uploads[0]["presigned_url"] == "old"
        assert uploads[1]["presigned_url"] == "https://new"
        assert uploads[1]["document_id"] == "new-doc-id"
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["uploads"] == 2

    def test_handle_document_upload_session_not_found(
        self,
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """Test document upload when session not found raises service error"""
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = SessionNotFoundError("Session not found")

        document_data = CreateDocumentsData(
            filename="test.pdf",
            presigned_url="https://s3.example.com/test.pdf",
            provider_name=random_provider_name,
        )

        service = DocumentsService(mock_session_svc)
        with pytest.raises(OrchestratorServiceError) as exc_info:
            service.handle_document_upload(session_id, document_data)
        assert "Session not found" in str(exc_info.value)

    def test_handle_document_upload_masks_password(
        self,
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        """The returned document never echoes the raw password back."""
        mock_session_svc = MagicMock()
        session = _session_with_data()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session

        document_data = CreateDocumentsData(
            filename="test.pdf",
            presigned_url="https://s3.example.com/test.pdf",
            password="super-secret",
            provider_name=random_provider_name,
        )

        service = DocumentsService(mock_session_svc)
        result = service.handle_document_upload(session_id, document_data)

        assert result.password != "super-secret"
        assert datetime.fromisoformat(result.created_at)

    def test_handle_document_upload_wraps_unexpected_errors(
        self,
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = RuntimeError("boom")

        document_data = CreateDocumentsData(
            filename="test.pdf",
            presigned_url="https://s3.example.com/test.pdf",
            provider_name=random_provider_name,
        )

        service = DocumentsService(mock_session_svc)
        with pytest.raises(OrchestratorServiceError, match="Failed to create document"):
            service.handle_document_upload(session_id, document_data)

    def test_handle_document_uploads_reraises_db_errors(
        self,
        session_id: UUID,
        random_provider_name: str,
    ) -> None:
        from sqlalchemy.exc import OperationalError

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = OperationalError("SELECT 1", None, Exception("auth"))

        document_data = UploadDocumentsRequest(
            filename="test.pdf",
            presigned_url="https://s3.example.com/test.pdf",
            password=None,
            metadata={},
            provider_name=random_provider_name,
        )

        service = DocumentsService(mock_session_svc)
        with pytest.raises(OperationalError):
            service.handle_document_uploads(session_id, [document_data])

    def test_delete_document_success(
        self,
        session_id: UUID,
    ) -> None:
        """Removes the upload and matching response from session JSON; counters passed to update_session."""
        doc_id = uuid4()
        doc_id_str = str(doc_id)
        upload = {"document_id": doc_id_str, "status": "received", "filename": "a.pdf"}
        response_record = {"document_id": doc_id_str, "status": "completed"}
        session = _session_with_data({"uploads": [upload], "responses": [response_record]})
        session.status = "in_progress"

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = session

        DocumentsService(mock_session_svc).delete_document(session_id, doc_id)

        assert session.data["uploads"] == []
        assert session.data["responses"] == []
        mock_session_svc.get_session.assert_called_once_with(session_id, lock=True)
        _, kwargs = mock_session_svc.update_session.call_args
        assert kwargs["uploads"] == 0
        assert kwargs["responses"] == 0

    def test_delete_document_not_found(
        self,
        session_id: UUID,
    ) -> None:
        """Raises DocumentNotFoundError when document_id is absent; no update is made."""
        session = _session_with_data({"uploads": [], "responses": []})
        session.status = "in_progress"

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session

        with pytest.raises(DocumentNotFoundError):
            DocumentsService(mock_session_svc).delete_document(session_id, uuid4())

        mock_session_svc.update_session.assert_not_called()

    def test_delete_document_status_gate(
        self,
        session_id: UUID,
    ) -> None:
        """Raises SessionUpdateError when session is in a blocked status."""
        doc_id = uuid4()
        upload = {"document_id": str(doc_id), "status": "received", "filename": "a.pdf"}
        session = _session_with_data({"uploads": [upload], "responses": []})
        session.status = SessionStatus.EVALUATING.value

        mock_session_svc = MagicMock()
        mock_session_svc.get_session.return_value = session

        with pytest.raises(SessionUpdateError, match="not permitted"):
            DocumentsService(mock_session_svc).delete_document(session_id, doc_id)

        mock_session_svc.update_session.assert_not_called()

    def test_delete_document_session_not_found(
        self,
        session_id: UUID,
    ) -> None:
        """Raises SessionNotFoundError propagated from session_service.get_session."""
        mock_session_svc = MagicMock()
        mock_session_svc.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            DocumentsService(mock_session_svc).delete_document(session_id, uuid4())
