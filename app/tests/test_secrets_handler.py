"""Tests for SecretsHandler hardening (MCAST-1559)."""

import json
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from app.integration.aws.secrets import SecretsHandler
from app.mapping.types import MessageTemplate
from app.tests.unit.mapping.test_secrets_model import UAT_COMMUNICATION_TEMPLATES_JSON
from app.utils.exceptions import DependencyError


def _handler_without_init() -> tuple[SecretsHandler, MagicMock]:
    handler = object.__new__(SecretsHandler)
    client = MagicMock()
    handler.client = client
    return handler, client


def _client_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code, "Message": "boom"}}, "GetSecretValue")


def test_get_secret_resource_not_found_returns_none():
    handler, client = _handler_without_init()
    client.get_secret_value.side_effect = _client_error("ResourceNotFoundException")
    assert handler._get_secret("rds-arn", version_stage="AWSPENDING") is None  # type: ignore


def test_get_secret_other_client_error_raises_dependency_failure():
    handler, client = _handler_without_init()
    client.get_secret_value.side_effect = _client_error("AccessDeniedException")
    with pytest.raises(DependencyError):
        handler._get_secret("rds-arn")  # type: ignore


def test_get_secret_generic_exception_raises_dependency_failure():
    handler, client = _handler_without_init()
    client.get_secret_value.side_effect = RuntimeError("network down")
    with pytest.raises(DependencyError):
        handler._get_secret("app-arn")  # type: ignore


def test_dependency_failure_is_503():
    err = DependencyError("secrets manager unreachable")
    assert err.status_code == 503


def test_create_client_failure_raises_dependency_error():
    handler = object.__new__(SecretsHandler)
    handler.region = "eu-west-1"
    handler.session = MagicMock()
    handler.session.client.side_effect = RuntimeError("no credentials")

    with pytest.raises(DependencyError, match="Failed to create secretsmanager client"):
        handler._create_client()  # type: ignore


def test_get_secret_success_returns_parsed_dict():
    handler, client = _handler_without_init()
    client.get_secret_value.return_value = {
        "SecretString": json.dumps({"token": "secret-value"})
    }

    result = handler._get_secret("auth-arn")  # type: ignore

    assert result == {"token": "secret-value"}
    client.get_secret_value.assert_called_once_with(SecretId="auth-arn")


def test_get_auth_secrets_when_arn_present():
    handler, _client = _handler_without_init()

    with (
        patch.object(
            handler, "_get_secret", return_value={"token": "auth-token"}
        ) as mock_get,
        patch(
            "app.integration.aws.secrets.get_environment_variable",
            return_value="auth-token",
        ) as mock_env,
    ):
        result = handler._get_auth_secrets("arn:aws:secretsmanager:eu-west-1:123:secret:auth")  # type: ignore

    mock_get.assert_called_once_with("arn:aws:secretsmanager:eu-west-1:123:secret:auth")
    mock_env.assert_called_once_with("token", {"token": "auth-token"})
    assert result == {"token": "auth-token"}


def test_get_secrets_non_pipeline_merges_auth_secrets():
    handler, _client = _handler_without_init()

    def safely(key: str, secrets: dict[str, Any] | None) -> str | None:
        if secrets is None and key in {"environment", "pipeline"}:
            return None
        return None

    required = {
        "db_host": "db",
        "db_name": "faas",
        "db_port": "5432",
        "db_username": "user",
        "db_password": "pass",
        "environment": "uat",
        "doc2data_api_url": "http://d2d",
        "orchestrator_api_url": "http://orch",
        "bureau_api_url": "http://bureau",
        "crm_api_url": "http://crm",
        "offer_api_url": "http://offer",
        "otp_service_url": "http://otp",
        "databricks_host": "https://dbx",
        "databricks_client_id": "id",
        "databricks_client_secret": "secret",
        "databricks_scope": "all",
        "databricks_token_endpoint": "/token",
        "databricks_grant_type": "client_credentials",
        "databricks_job_id": "1",
        "databricks_job_run_endpoint": "/run",
        "offer_link_base_url": "https://offer.link",
        "rds_secret_arn": "rds-arn",
        "auth_secret_arn": "auth-arn",
        "env_secret_arn": "faas-arn",
        "communication_templates": {
            "offer_approved": "HX718c31fc466865e717b1c8fc1ae262bd",
            "offer_declined": "HXa6290bafc7163f7ceda576809da9850a",
            "pending_review": "HX74bac1993b8b4b7d7e4e5bb7648d6003",
            "session_failed": "HX74bac1993b8b4b7d7e4e5bb7648d6003",
            "offer_subject_to_financial_data": "HXa321502f8a751581be1670e980311b1a",
            "offer_subject_to_underwriting": "HX892e4f909f817e8d134d7d8783b1bfc5",
        },
    }

    with (
        patch(
            "app.integration.aws.secrets.get_environment_variable_safely",
            side_effect=safely,
        ),
        patch.object(handler, "_get_application_secrets", return_value=required),
        patch.object(handler, "_get_rds_secrets", return_value={}),
        patch.object(handler, "_get_env_secrets", return_value={}),
        patch.object(
            handler, "_get_auth_secrets", return_value={"token": "merged-token"}
        ) as mock_auth,
    ):
        secrets = handler._get_secrets("app-arn")  # type: ignore

    mock_auth.assert_called_once_with("auth-arn")
    assert secrets.token == "merged-token"


def test_get_secrets_pipeline_loads_token_from_environment():
    handler, _client = _handler_without_init()

    def safely(key: str, secrets: dict[str, Any] | None) -> str | None:
        if key == "pipeline":
            return "true"
        if key == "environment":
            return "test"
        return None

    required = {
        "db_host": "database-test",
        "db_name": "faas",
        "db_port": "5432",
        "db_username": "user",
        "db_password": "pass",
        "doc2data_api_url": "http://d2d",
        "orchestrator_api_url": "http://orch",
        "bureau_api_url": "http://bureau",
        "crm_api_url": "http://crm",
        "offer_api_url": "http://offer",
        "otp_service_url": "http://otp",
        "databricks_host": "https://dbx",
        "databricks_client_id": "id",
        "databricks_client_secret": "secret",
        "databricks_scope": "all",
        "databricks_token_endpoint": "/token",
        "databricks_grant_type": "client_credentials",
        "databricks_job_id": "1",
        "databricks_job_run_endpoint": "/run",
        "offer_link_base_url": "https://offer.link",
        "communication_templates": {
            "offer_approved": "HX718c31fc466865e717b1c8fc1ae262bd",
            "offer_declined": "HXa6290bafc7163f7ceda576809da9850a",
            "pending_review": "HX74bac1993b8b4b7d7e4e5bb7648d6003",
            "session_failed": "HX74bac1993b8b4b7d7e4e5bb7648d6003",
            "offer_subject_to_financial_data": "HXa321502f8a751581be1670e980311b1a",
            "offer_subject_to_underwriting": "HX892e4f909f817e8d134d7d8783b1bfc5",
        },
        "rds_secret_arn": None,
        "auth_secret_arn": None,
        "env_secret_arn": None,
    }

    with (
        patch(
            "app.integration.aws.secrets.get_environment_variable_safely",
            side_effect=safely,
        ),
        patch.object(handler, "_get_application_secrets", return_value=required),
        patch.object(handler, "_get_rds_secrets", return_value={}),
        patch.object(handler, "_get_env_secrets", return_value={}),
        patch.object(
            handler, "_get_auth_secrets", return_value={"token": "pipeline-token"}
        ) as mock_auth,
    ):
        secrets = handler._get_secrets("")  # type: ignore

    mock_auth.assert_called_once_with(None)
    assert secrets.token == "pipeline-token"
    assert secrets.db_host == "localhost"


def test_get_application_secrets_parses_uat_communication_templates_json() -> None:
    handler, _client = _handler_without_init()
    stored = {
        "db_host": "db",
        "db_name": "faas",
        "db_port": "5432",
        "databricks_host": "https://dbx",
        "databricks_client_id": "id",
        "databricks_client_secret": "secret",
        "databricks_grant_type": "client_credentials",
        "databricks_scope": "all",
        "databricks_token_endpoint": "/token",
        "databricks_job_id": "1",
        "databricks_job_run_endpoint": "/run",
        "offer_link_base_url": "https://offer.link",
        "communication_templates": UAT_COMMUNICATION_TEMPLATES_JSON,
    }

    def env(key: str, secrets: dict[str, Any] | None) -> Any:
        assert secrets is not None
        return secrets[key]

    def safely(key: str, secrets: dict[str, Any] | None) -> Any:
        if secrets is None:
            return None
        return secrets.get(key)

    with (
        patch.object(handler, "_get_secret", return_value=stored),
        patch("app.integration.aws.secrets.get_environment_variable", side_effect=env),
        patch(
            "app.integration.aws.secrets.get_environment_variable_safely",
            side_effect=safely,
        ),
    ):
        result = handler._get_application_secrets("app-arn")  # type: ignore

    assert result["s2o_base_url"] == "https://business.funding.gotyme.co.za/"
    templates = result["communication_templates"]
    assert (
        templates[MessageTemplate.OFFER_SUBJECT_TO_FINANCIAL_DATA.value]
        == "HXa321502f8a751581be1670e980311b1a"
    )
    assert (
        templates[MessageTemplate.OFFER_SUBJECT_TO_UNDERWRITING.value]
        == "HX892e4f909f817e8d134d7d8783b1bfc5"
    )
