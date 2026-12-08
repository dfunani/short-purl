"""Integration tests for SecretsHandler.

This module demonstrates how to test AWS Secrets Manager integration:
- Mocking boto3 clients
- Testing secret retrieval
- Error handling for secrets manager operations
"""

import json
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from app.integration.aws.secrets import SecretsHandler
from app.mapping.models.secrets import Secrets
from app.mapping.types import MessageTemplate
from app.utils.exceptions import DependencyError


@pytest.mark.integration
class TestSecretsHandler:
    """Test class for SecretsHandler integration"""

    @pytest.fixture
    def secret_arn(self):
        """Test secret ARN"""
        return "arn:aws:secretsmanager:eu-west-1:123456789:secret:test-secret"

    @pytest.fixture
    def mock_secrets_data(self):
        """Mock secrets data from AWS Secrets Manager"""
        return {
            "db_host": "test-db-host",
            "db_name": "test_db",
            "db_port": "5432",
            "rds_secret_arn": "arn:aws:secretsmanager:eu-west-1:123456789:secret:rds-secret",
            "auth_secret_arn": "arn:aws:secretsmanager:eu-west-1:123456789:secret:auth-secret",
            "env_secret_arn": "arn:aws:secretsmanager:eu-west-1:123456789:secret:faas-env-secret",
            "databricks_host": "https://test.example.com/databricks",
            "databricks_client_id": "test_client_id",
            "databricks_client_secret": "test_client_secret",
            "databricks_job_id": "test_job_id",
            "databricks_scope": "test_scope",
            "databricks_grant_type": "test_grant_type",
            "databricks_job_run_endpoint": "test_job_run_endpoint",
            "databricks_token_endpoint": "test_token_endpoint",
            "session_ttl": 43200,
            "individual_ruleset_id": "test_individual_ruleset_id",
            "company_ruleset_id": "test_company_ruleset_id",
            "enable_bureau_evaluation": True,
            "enable_pre_existing_accounts": True,
            "enable_pre_existing_offers": True,
            "enable_crm_opportunity": True,
            "is_otp_enabled": True,
            "is_communications_enabled": False,
            "is_v2_enabled": True,
            "messages_batch_size": 10,
            "offer_link_base_url": "https://www.offer.com/offer",
            "communication_templates": (
                '{"offer_approved": "HX718c31fc466865e717b1c8fc1ae262bd", '
                '"offer_declined": "HXa6290bafc7163f7ceda576809da9850a", '
                '"pending_review": "HX74bac1993b8b4b7d7e4e5bb7648d6003", '
                '"session_failed": "HX74bac1993b8b4b7d7e4e5bb7648d6003", '
                '"offer_subject_to_financial_data": "HXa321502f8a751581be1670e980311b1a", '
                '"offer_subject_to_underwriting": "HX892e4f909f817e8d134d7d8783b1bfc5" }'
            ),
        }

    @pytest.fixture
    def mock_rds_secrets_data(self):
        """Mock RDS secrets data"""
        return {
            "username": "test_user",
            "password": "test_password",
        }

    @pytest.fixture
    def mock_auth_secrets_data(self):
        """Mock auth secrets data"""
        return {
            "token": "test_token",
        }

    @pytest.fixture
    def mock_env_secrets_data(self):
        """Mock FAAS env secrets data"""
        return {
            "doc2data_api_url": "https://test.example.com/doc2data",
            "orchestrator_api_url": "https://test.example.com/orchestrator",
            "bureau_api_url": "https://test.example.com/bureau",
            "crm_api_url": "https://test.example.com/crm",
            "offer_api_url": "https://test.example.com/offer",
            "otp_service_url": "https://test.example.com/otp",
        }

    @patch("app.integration.aws.secrets.get_environment_variable")
    @patch("app.integration.aws.secrets.get_environment_variable_safely")
    @patch("app.integration.aws.secrets.boto3.session.Session")
    def test_secrets_handler_initialization(
        self,
        mock_session: MagicMock,
        mock_get_env_safely: MagicMock,
        mock_get_env: MagicMock,
        secret_arn: str,
        mock_secrets_data: dict[str, Any],
        mock_rds_secrets_data: dict[str, Any],
        mock_auth_secrets_data: dict[str, Any],
        mock_env_secrets_data: dict[str, Any],
    ):
        """Test successful SecretsHandler initialization"""
        # Arrange
        mock_boto_session = MagicMock()
        mock_secrets_client = MagicMock()

        # Mock get_secret_value responses (RDS tries AWSPENDING first, then AWSCURRENT).
        # The production code calls ``get_secret_value(SecretId=..., VersionStage=...)``
        # with keyword arguments, so read them from kwargs.
        def get_secret_side_effect(**kwargs: Any) -> dict[str, Any]:
            secret_id = kwargs["SecretId"]
            version_stage = kwargs.get("VersionStage")
            if version_stage == "AWSPENDING":
                raise ClientError(
                    {"Error": {"Code": "ResourceNotFoundException"}},
                    "GetSecretValue",
                )
            if "rds" in secret_id:
                return {"SecretString": json.dumps(mock_rds_secrets_data)}
            if "auth" in secret_id:
                return {"SecretString": json.dumps(mock_auth_secrets_data)}
            if "faas" in secret_id:
                return {"SecretString": json.dumps(mock_env_secrets_data)}
            return {"SecretString": json.dumps(mock_secrets_data)}

        mock_secrets_client.get_secret_value.side_effect = get_secret_side_effect
        mock_boto_session.client.return_value = mock_secrets_client
        mock_session.return_value = mock_boto_session

        def get_env_safely_side_effect(
            key: str, secrets: dict[str, Any] | None
        ) -> str | None:
            if secrets is None:
                if key == "environment":
                    return "test"
                if key == "pipeline":
                    return None
                return None
            return secrets.get(key)

        def get_env_side_effect(key: str, secrets: dict[str, Any]) -> str:
            return secrets[key]

        # Mock environment variable helpers
        mock_get_env_safely.side_effect = get_env_safely_side_effect
        mock_get_env.side_effect = get_env_side_effect

        # Act
        handler = SecretsHandler(secret_arn)

        # Assert
        assert handler.secrets is not None
        assert isinstance(handler.secrets, Secrets)
        assert handler.secrets.db_host == "test-db-host"
        assert handler.secrets.db_name == "test_db"
        assert handler.secrets.db_username == "test_user"
        assert handler.secrets.db_password == "test_password"
        assert handler.secrets.token == "test_token"
        assert handler.secrets.is_otp_enabled is True
        assert handler.secrets.is_v2_enabled is True
        assert (
            handler.secrets.communication_templates[
                MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA
            ]
            == "HXa321502f8a751581be1670e980311b1a"
        )
        assert (
            handler.secrets.communication_templates[
                MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING
            ]
            == "HX892e4f909f817e8d134d7d8783b1bfc5"
        )

    @patch("app.integration.aws.secrets.boto3.session.Session")
    def test_secrets_handler_client_creation_error(
        self, mock_session: MagicMock, secret_arn: str
    ):
        """Test SecretsHandler initialization with client creation error"""
        # Arrange
        mock_boto_session = MagicMock()
        mock_boto_session.client.side_effect = Exception("Failed to create client")
        mock_session.return_value = mock_boto_session

        # Act & Assert
        with pytest.raises(DependencyError) as exc_info:
            SecretsHandler(secret_arn)
        assert "secretsmanager client" in str(exc_info.value).lower()

    @patch("app.integration.aws.secrets.get_environment_variable")
    @patch("app.integration.aws.secrets.get_environment_variable_safely")
    @patch("app.integration.aws.secrets.boto3.session.Session")
    def test_secrets_handler_get_secret_error(
        self,
        mock_session: MagicMock,
        mock_get_env_safely: MagicMock,
        mock_get_env: MagicMock,
        secret_arn: str,
    ):
        """Test SecretsHandler with secret retrieval error"""
        # Arrange
        mock_boto_session = MagicMock()
        mock_secrets_client = MagicMock()
        mock_secrets_client.get_secret_value.side_effect = Exception(
            "Failed to get secret"
        )
        mock_boto_session.client.return_value = mock_secrets_client
        mock_session.return_value = mock_boto_session

        # Mock environment variable helpers
        mock_get_env_safely.return_value = None
        mock_get_env.side_effect = KeyError("Key not found")

        # Act & Assert
        with pytest.raises(DependencyError) as exc_info:
            SecretsHandler(secret_arn)
        assert "Secrets Manager" in str(exc_info.value)
