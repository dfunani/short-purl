"""Unit tests for S3Service."""

from unittest.mock import MagicMock, patch

import pytest


@pytest.mark.unit
class TestS3Service:
    @patch("app.integration.aws.s3.boto3.client")
    def test_init_creates_s3_client(self, mock_boto_client: MagicMock) -> None:
        from app.integration.aws.s3 import S3Service

        mock_client = MagicMock()
        mock_boto_client.return_value = mock_client

        service = S3Service()

        mock_boto_client.assert_called_once_with("s3")
        assert service.client is mock_client
        assert service.logger is not None
