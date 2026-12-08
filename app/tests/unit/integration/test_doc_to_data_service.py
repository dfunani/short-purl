"""Unit tests for DocToDataService (Lambda invocations to doc2data)."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.utils.exceptions import OrchestratorServiceError


@pytest.mark.unit
class TestDocToDataService:
    @pytest.fixture
    def mock_lambda(self) -> MagicMock:
        return MagicMock()

    @pytest.fixture
    def service(self, mock_lambda: MagicMock) -> object:
        with patch("app.integration.doc_to_data.app_secrets") as mock_secrets:
            mock_secrets.orchestrator_api_url = "https://orchestrator.example.com"
            mock_secrets.environment = "uat"
            from app.integration.doc_to_data import DocToDataService

            return DocToDataService(lambda_service=mock_lambda)

    def test_get_presigned_url_success(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        document_id = str(uuid4())
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "document_id": document_id,
            "status": "waiting_for_upload",
            "upload_url": "https://s3.example.com/upload",
            "upload_method": "PUT",
            "content_type": "application/pdf",
            "s3_key": "doc/spike/test.pdf",
            "callback_uri": "https://orchestrator.example.com/api/v2/webhooks/doc-to-data/123",
            "provider_name": "spike",
        }

        result = service.get_presigned_url(  # type: ignore[attr-defined]
            callback_endpoint="/api/v2/webhooks/doc-to-data/123",
            filename="test.pdf",
            provider_name="spike",
        )

        assert result.upload_url == "https://s3.example.com/upload"
        assert result.document_id == document_id
        mock_lambda.invoke_lambda_function_sync.assert_called_once()
        call_kwargs = mock_lambda.invoke_lambda_function_sync.call_args.kwargs
        assert call_kwargs["function_name"] == "faas-doc2data-uat"
        assert call_kwargs["payload"]["event_type"] == "sync"
        assert (
            call_kwargs["payload"]["sync_function"]
            == "app.api.events.documents.create_document_pre_signed"
        )
        assert call_kwargs["payload"]["params"]["filename"] == "test.pdf"
        assert call_kwargs["payload"]["params"]["provider_name"] == "spike"
        assert call_kwargs["payload"]["params"]["callback_uri"].endswith(
            "/api/v2/webhooks/doc-to-data/123"
        )

    def test_upload_document_success(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        document_id = str(uuid4())
        mock_lambda.invoke_lambda_function_sync.return_value = {
            "document_id": document_id,
            "status": "submitted",
            "s3_key": "doc/spike/test.pdf",
            "callback_uri": "https://orchestrator.example.com/callback",
            "provider_name": "spike",
        }

        result = service.upload_document(  # type: ignore[attr-defined]
            callback_endpoint="/api/v1/webhooks/doc-to-data/123",
            filename="test.pdf",
            presigned_url="https://s3.example.com/file.pdf",
            password="pw",
            metadata={"k": "v"},
            provider_name="spike",
        )

        assert result.document_id == document_id
        call_kwargs = mock_lambda.invoke_lambda_function_sync.call_args.kwargs
        assert call_kwargs["function_name"] == "faas-doc2data-uat"
        assert (
            call_kwargs["payload"]["sync_function"]
            == "app.api.events.documents.create_document"
        )
        body = call_kwargs["payload"]["params"]
        assert body["location"] == "https://s3.example.com/file.pdf"
        assert body["password"] == "pw"
        assert body["metadata"] == {"k": "v"}

    def test_upload_document_failure_raises(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        mock_lambda.invoke_lambda_function_sync.side_effect = OrchestratorServiceError(
            "Error invoking Lambda function: boom"
        )

        with pytest.raises(OrchestratorServiceError, match="invoking Lambda"):
            service.upload_document(  # type: ignore[attr-defined]
                callback_endpoint="/api/v1/webhooks/doc-to-data/123",
                filename="test.pdf",
                presigned_url="https://s3.example.com/file.pdf",
            )

    def test_upload_document_invalid_payload_raises(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        mock_lambda.invoke_lambda_function_sync.return_value = {"status": "submitted"}

        with pytest.raises(OrchestratorServiceError, match="Failed to upload document"):
            service.upload_document(  # type: ignore[attr-defined]
                callback_endpoint="/api/v1/webhooks/doc-to-data/123",
                filename="test.pdf",
                presigned_url="https://s3.example.com/file.pdf",
            )

    def test_upload_document_non_dict_response_raises(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        mock_lambda.invoke_lambda_function_sync.return_value = "not-a-dict"

        with pytest.raises(OrchestratorServiceError, match="Unexpected Doc-to-Data"):
            service.upload_document(  # type: ignore[attr-defined]
                callback_endpoint="/api/v1/webhooks/doc-to-data/123",
                filename="test.pdf",
                presigned_url="https://s3.example.com/file.pdf",
            )

    def test_build_request_includes_password_when_provided(
        self, service: object
    ) -> None:
        request = service.build_request(  # type: ignore[attr-defined]
            callback_endpoint="/cb",
            filename="f.pdf",
            password="secret",
        )
        assert request["password"] == "secret"
        assert request["filename"] == "f.pdf"

    def test_build_request_without_password_omits_field(self, service: object) -> None:
        request = service.build_request(callback_endpoint="/cb", filename="f.pdf")  # type: ignore[attr-defined]
        assert "password" not in request

    def test_get_presigned_url_failure_raises(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        mock_lambda.invoke_lambda_function_sync.side_effect = OrchestratorServiceError(
            "Error invoking Lambda function: boom"
        )

        with pytest.raises(OrchestratorServiceError, match="invoking Lambda"):
            service.get_presigned_url(  # type: ignore[attr-defined]
                callback_endpoint="/api/v2/webhooks/doc-to-data/123",
                filename="test.pdf",
            )

    def test_get_presigned_url_invalid_payload_raises(
        self, mock_lambda: MagicMock, service: object
    ) -> None:
        mock_lambda.invoke_lambda_function_sync.return_value = {"upload_url": ""}

        with pytest.raises(
            OrchestratorServiceError, match="Failed to get presigned URL"
        ):
            service.get_presigned_url(  # type: ignore[attr-defined]
                callback_endpoint="/api/v2/webhooks/doc-to-data/123",
                filename="test.pdf",
            )
