"""Unit tests for document utility helpers."""

from datetime import datetime

import pytest

from app.utils.documents import (
    get_key_index,
    handle_duplicate_document,
    handle_duplicate_response,
    mask_password,
    parse_datetime,
)


@pytest.mark.unit
class TestDocumentUtils:
    def test_get_key_index_found(self) -> None:
        uploads = [{"filename": "a.pdf"}, {"filename": "b.pdf"}]
        assert get_key_index(uploads, "filename", "b.pdf") == 1

    def test_get_key_index_missing(self) -> None:
        assert get_key_index([], "filename", "x.pdf") is None

    def test_mask_password_masks(self) -> None:
        assert mask_password("secret") == "******"

    def test_mask_password_none(self) -> None:
        assert mask_password(None) is None

    def test_parse_datetime_from_string(self) -> None:
        assert parse_datetime("2020-01-01T00:00:00") == "2020-01-01T00:00:00"

    def test_parse_datetime_non_string_returns_now_iso(self) -> None:
        result = parse_datetime(datetime(2020, 1, 1))
        assert "T" in result

    def test_handle_duplicate_document_appends_when_new(self) -> None:
        uploads: list[dict] = []
        upload = {"filename": "new.pdf", "status": "submitted"}
        result = handle_duplicate_document(uploads, upload, "new.pdf")
        assert len(result["uploads"]) == 1
        assert result["stored"]["filename"] == "new.pdf"

    def test_handle_duplicate_document_merges_existing(self) -> None:
        uploads = [{"filename": "dup.pdf", "status": "old", "created_at": "keep-me"}]
        upload = {"filename": "dup.pdf", "status": "new"}
        result = handle_duplicate_document(uploads, upload, "dup.pdf")
        assert result["stored"]["status"] == "new"
        assert result["stored"]["created_at"] == "keep-me"

    def test_handle_duplicate_response_appends_when_new(self) -> None:
        responses: list[dict] = []
        response = {"filename": "a.pdf", "status": "OCR_COMPLETED"}
        result = handle_duplicate_response(responses, response, "a.pdf", "doc-1")
        assert len(result["responses"]) == 1

    def test_handle_duplicate_response_merges_by_filename(self) -> None:
        responses = [{"filename": "a.pdf", "status": "pending"}]
        response = {"filename": "a.pdf", "status": "OCR_COMPLETED"}
        result = handle_duplicate_response(responses, response, "a.pdf", "doc-1")
        assert result["stored"]["status"] == "OCR_COMPLETED"

    def test_handle_duplicate_response_merges_by_document_id(self) -> None:
        responses = [{"document_id": "doc-1", "status": "pending"}]
        response = {"document_id": "doc-1", "status": "OCR_COMPLETED"}
        result = handle_duplicate_response(responses, response, None, "doc-1")
        assert result["stored"]["status"] == "OCR_COMPLETED"
