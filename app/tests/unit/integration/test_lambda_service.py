"""Unit tests for LambdaService."""

import json
from io import BytesIO
from unittest.mock import MagicMock, patch

import pytest

from app.utils.exceptions import OrchestratorServiceError


@pytest.mark.unit
class TestLambdaService:
    @patch("app.integration.aws.lambdas.boto3.client")
    def test_invoke_lambda_function_async_success(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.lambdas import LambdaService

        mock_boto_client.return_value.invoke.return_value = {"StatusCode": 202}
        service = LambdaService()

        service.invoke_lambda_function_async("faas-test", {"event_type": "async"})

        mock_boto_client.return_value.invoke.assert_called_once()
        call_kwargs = mock_boto_client.return_value.invoke.call_args.kwargs
        assert call_kwargs["FunctionName"] == "faas-test"
        assert call_kwargs["InvocationType"] == "Event"
        assert json.loads(call_kwargs["Payload"]) == {"event_type": "async"}

    @patch("app.integration.aws.lambdas.boto3.client")
    def test_invoke_lambda_function_async_failure_raises(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.lambdas import LambdaService

        mock_boto_client.return_value.invoke.side_effect = RuntimeError("network down")
        service = LambdaService()

        with pytest.raises(OrchestratorServiceError, match="Error invoking Lambda function"):
            service.invoke_lambda_function_async("faas-test", {"event_type": "async"})

    @patch("app.integration.aws.lambdas.boto3.client")
    def test_invoke_lambda_function_sync_success(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.lambdas import LambdaService

        payload = {"status": 200, "data": {"ok": True}}
        mock_boto_client.return_value.invoke.return_value = {"Payload": BytesIO(json.dumps(payload).encode("utf-8"))}
        service = LambdaService()

        result = service.invoke_lambda_function_sync("faas-test", {"event_type": "sync"})

        assert result == payload
        call_kwargs = mock_boto_client.return_value.invoke.call_args.kwargs
        assert call_kwargs["InvocationType"] == "RequestResponse"

    @patch("app.integration.aws.lambdas.boto3.client")
    def test_invoke_lambda_function_sync_missing_payload_raises(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.lambdas import LambdaService

        mock_boto_client.return_value.invoke.return_value = {}
        service = LambdaService()

        with pytest.raises(OrchestratorServiceError, match="No payload returned"):
            service.invoke_lambda_function_sync("faas-test", {"event_type": "sync"})

    @patch("app.integration.aws.lambdas.boto3.client")
    def test_invoke_lambda_function_sync_failure_raises(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.lambdas import LambdaService

        mock_boto_client.return_value.invoke.side_effect = RuntimeError("network down")
        service = LambdaService()

        with pytest.raises(OrchestratorServiceError, match="Error invoking Lambda function"):
            service.invoke_lambda_function_sync("faas-test", {"event_type": "sync"})

    @patch("app.integration.aws.lambdas.boto3.client")
    def test_invoke_lambda_function_sync_invalid_payload_raises(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.lambdas import LambdaService

        mock_boto_client.return_value.invoke.return_value = {"Payload": BytesIO(b"not-json")}
        service = LambdaService()

        with pytest.raises(json.JSONDecodeError):
            service.invoke_lambda_function_sync("faas-test", {"event_type": "sync"})
