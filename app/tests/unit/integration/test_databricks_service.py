"""Unit tests for DatabricksService."""

from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest

from app.utils.exceptions import OrchestratorServiceError


@pytest.mark.unit
class TestDatabricksService:
    @patch("app.integration.databricks.requests.post")
    def test_get_token_success(self, mock_post: MagicMock) -> None:
        from app.integration.databricks import DatabricksService

        token_response = MagicMock()
        token_response.ok = True
        token_response.json.return_value = {"access_token": "test-token"}
        mock_post.return_value = token_response

        service = DatabricksService(uuid4())

        assert service.token == "test-token"
        mock_post.assert_called_once()

    @patch("app.integration.databricks.requests.post")
    def test_get_token_failure_raises(self, mock_post: MagicMock) -> None:
        from app.integration.databricks import DatabricksService

        token_response = MagicMock()
        token_response.ok = False
        token_response.text = "unauthorized"
        mock_post.return_value = token_response

        with pytest.raises(OrchestratorServiceError, match="Failed to get token"):
            DatabricksService(uuid4())

    @patch("app.integration.databricks.requests.post")
    def test_evaluate_documents_success(self, mock_post: MagicMock) -> None:
        from app.integration.databricks import DatabricksService

        token_response = MagicMock()
        token_response.ok = True
        token_response.json.return_value = {"access_token": "test-token"}
        run_response = MagicMock()
        run_response.ok = True
        run_response.json.return_value = {"run_id": 123, "number_in_job": 1}
        mock_post.side_effect = [token_response, run_response]

        service = DatabricksService(uuid4())
        result = service.evaluate_documents("job-1", "/api/2.1/jobs/run-now")

        assert result == {"run_id": 123, "number_in_job": 1}
        assert mock_post.call_count == 2

    @patch("app.integration.databricks.requests.post")
    def test_evaluate_documents_failure_raises(self, mock_post: MagicMock) -> None:
        from app.integration.databricks import DatabricksService

        token_response = MagicMock()
        token_response.ok = True
        token_response.json.return_value = {"access_token": "test-token"}
        run_response = MagicMock()
        run_response.ok = False
        run_response.text = "job failed"
        mock_post.side_effect = [token_response, run_response]

        service = DatabricksService(uuid4())
        with pytest.raises(OrchestratorServiceError, match="Failed to create client"):
            service.evaluate_documents("job-1", "/api/2.1/jobs/run-now")
