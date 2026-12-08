"""Unit tests for document upload async event handlers."""

import json
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.api.events.documents import handle_document_uploads, handle_document_uploads_async
from app.mapping.models.responses.integrations import DocToDataResponse
from app.mapping.types import SessionStatus
from app.tests.conftest import build_test_session_response
from app.utils.exceptions import SessionNotFoundError


def _session(uploads: list[dict] | None = None):
    session = build_test_session_response(
        status=SessionStatus.IN_PROGRESS.value,
        uploads=len(uploads or []),
        data={"uploads": uploads or [], "responses": []},
    )
    return session


@pytest.mark.unit
class TestHandleDocumentUploads:
    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_doc_to_data_service")
    @patch("app.api.events.documents.get_session_service")
    def test_session_not_found_raises(
        self,
        mock_get_session_service: MagicMock,
        mock_get_doc_to_data_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session_id = uuid4()
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.side_effect = SessionNotFoundError("Session not found")

        with pytest.raises(SessionNotFoundError):
            handle_document_uploads({"params": {"session_id": str(session_id)}})

        mock_get_doc_to_data_service.return_value.upload_document.assert_not_called()

    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_doc_to_data_service")
    @patch("app.api.events.documents.get_session_service")
    def test_uploads_received_documents(
        self,
        mock_get_session_service: MagicMock,
        mock_get_doc_to_data_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        uploads = [
            {
                "filename": "a.pdf",
                "presigned_url": "https://example.com/a.pdf",
                "password": None,
                "metadata": None,
                "provider_name": "spike",
                "status": "received",
            }
        ]
        session = _session(uploads)
        updated = _session([{**uploads[0], "status": "submitted", "document_id": "doc-1"}])

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_doc_to_data_svc = mock_get_doc_to_data_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_doc_to_data_svc.upload_document.return_value = DocToDataResponse(
            document_id="doc-1",
            status="submitted",
            s3_key="doc/spike/doc-1/a.pdf",
            callback_uri="https://example.com/callback",
            provider_name="spike",
        )
        mock_session_svc.update_session.return_value = updated

        result = handle_document_uploads({"params": {"session_id": str(session.session_id)}})

        parsed = json.loads(result)
        assert parsed["status"] == SessionStatus.IN_PROGRESS.value
        mock_doc_to_data_svc.upload_document.assert_called_once()
        mock_session_svc.update_session.assert_called_once()

    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_doc_to_data_service")
    @patch("app.api.events.documents.get_session_service")
    def test_upload_failure_marks_document_failed(
        self,
        mock_get_session_service: MagicMock,
        mock_get_doc_to_data_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        uploads = [
            {
                "filename": "a.pdf",
                "presigned_url": "https://example.com/a.pdf",
                "password": None,
                "metadata": None,
                "provider_name": "spike",
                "status": "received",
            }
        ]
        session = _session(uploads)
        updated = _session([{**uploads[0], "status": "failed"}])

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_doc_to_data_svc = mock_get_doc_to_data_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_doc_to_data_svc.upload_document.side_effect = RuntimeError("upload failed")
        mock_session_svc.update_session.return_value = updated

        handle_document_uploads({"params": {"session_id": str(session.session_id)}})

        update_kwargs = mock_session_svc.update_session.call_args.kwargs
        assert update_kwargs["data"]["uploads"][0]["status"] == "failed"

    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_doc_to_data_service")
    @patch("app.api.events.documents.get_session_service")
    def test_skips_non_received_uploads(
        self,
        mock_get_session_service: MagicMock,
        mock_get_doc_to_data_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        uploads = [
            {
                "filename": "a.pdf",
                "presigned_url": "https://example.com/a.pdf",
                "status": "submitted",
                "document_id": "doc-1",
            }
        ]
        session = _session(uploads)
        updated = _session(uploads)

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_session_svc = mock_get_session_service.return_value
        mock_session_svc.get_session.return_value = session
        mock_session_svc.update_session.return_value = updated

        handle_document_uploads({"params": {"session_id": str(session.session_id)}})

        mock_get_doc_to_data_service.return_value.upload_document.assert_not_called()


@pytest.mark.unit
class TestHandleDocumentUploadsAsync:
    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_crm_service")
    @patch("app.api.events.documents.get_session_service")
    def test_missing_opportunity_skips_crm(
        self,
        mock_get_session_service: MagicMock,
        mock_get_crm_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session()
        session.opportunity_id = None
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = session

        result = json.loads(handle_document_uploads_async({"params": {"session_id": str(session.session_id)}}))

        assert result["status"] == "MISSING_OPPORTUNITY_ID"
        mock_get_crm_service.return_value.s2o_document_upload.assert_not_called()

    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_crm_service")
    @patch("app.api.events.documents.get_session_service")
    def test_uploads_documents_for_opportunity(
        self,
        mock_get_session_service: MagicMock,
        mock_get_crm_service: MagicMock,
        mock_session_local: MagicMock,
    ) -> None:
        session = _session()
        session.opportunity_id = "006TESTOPPORTUNITY"
        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = session
        mock_get_crm_service.return_value.s2o_document_upload.return_value = {"uploaded": 2}

        result = json.loads(handle_document_uploads_async({"params": {"session_id": str(session.session_id)}}))

        assert result == {"uploaded": 2}
        mock_get_crm_service.return_value.s2o_document_upload.assert_called_once_with(
            application_id="",
            opportunity_id="006TESTOPPORTUNITY",
            session_id=session.session_id,
        )

    @patch("app.api.events.documents.time.sleep")
    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_crm_service")
    @patch("app.api.events.documents.get_session_service")
    def test_waits_for_ocr_responses_then_uploads(
        self,
        mock_get_session_service: MagicMock,
        mock_get_crm_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
    ) -> None:
        pending = build_test_session_response(
            status=SessionStatus.IN_PROGRESS.value,
            uploads=1,
            responses=0,
            opportunity_id="006TESTOPPORTUNITY",
            data={"uploads": [{"filename": "a.pdf"}], "responses": []},
        )
        ready = build_test_session_response(
            session_id=pending.session_id,
            status=SessionStatus.IN_PROGRESS.value,
            uploads=1,
            responses=1,
            opportunity_id="006TESTOPPORTUNITY",
            data={
                "uploads": [{"filename": "a.pdf"}],
                "responses": [{"filename": "a.pdf", "status": "OCR_COMPLETED"}],
            },
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.side_effect = [pending, ready]
        mock_get_crm_service.return_value.s2o_document_upload.return_value = {"uploaded": 1}

        result = json.loads(handle_document_uploads_async({"params": {"session_id": str(pending.session_id)}}))

        assert result == {"uploaded": 1}
        mock_sleep.assert_called_once_with(10)
        assert mock_get_session_service.return_value.get_session.call_count == 2
        mock_get_crm_service.return_value.s2o_document_upload.assert_called_once_with(
            application_id="",
            opportunity_id="006TESTOPPORTUNITY",
            session_id=ready.session_id,
        )

    @patch("app.api.events.documents.time.sleep")
    @patch("app.api.events.documents.SessionLocal")
    @patch("app.api.events.documents.get_crm_service")
    @patch("app.api.events.documents.get_session_service")
    def test_wait_timeout_finalizes_when_responses_still_incomplete(
        self,
        mock_get_session_service: MagicMock,
        mock_get_crm_service: MagicMock,
        mock_session_local: MagicMock,
        mock_sleep: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("app.api.events.documents._OCR_WAIT_ATTEMPTS", 2)
        monkeypatch.setattr("app.api.events.documents._OCR_WAIT_SECONDS", 0)

        pending = build_test_session_response(
            status=SessionStatus.IN_PROGRESS.value,
            uploads=1,
            responses=0,
            opportunity_id="006TESTOPPORTUNITY",
            data={"uploads": [{"filename": "a.pdf"}], "responses": []},
        )

        mock_session_local.return_value.__enter__.return_value = MagicMock()
        mock_get_session_service.return_value.get_session.return_value = pending
        mock_get_crm_service.return_value.s2o_document_upload.return_value = {"uploaded": 0}

        result = json.loads(handle_document_uploads_async({"params": {"session_id": str(pending.session_id)}}))

        assert result == {"uploaded": 0}
        assert mock_sleep.call_count == 2
        assert mock_get_session_service.return_value.get_session.call_count == 3
        mock_get_crm_service.return_value.s2o_document_upload.assert_called_once()
