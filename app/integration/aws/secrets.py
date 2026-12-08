import json
from typing import Any

import boto3
from botocore.exceptions import ClientError
from mypy_boto3_secretsmanager import SecretsManagerClient as SecretsManagerClientType

from app.mapping.models.secrets import Secrets
from app.utils import logger
from app.utils.exceptions import DependencyError
from app.utils.helpers import get_environment_variable, get_environment_variable_safely


class SecretsHandler:
    def __init__(self, secret_arn: str) -> None:
        self.region = "eu-west-1"

        self.session = boto3.session.Session()
        self.client = self._create_client()

        self.secrets = self._get_secrets(secret_arn)
        logger.info(f"{str(self.secrets.environment).title()} Secrets Loaded.")

    def _create_client(self) -> SecretsManagerClientType:
        try:
            client = self.session.client(
                service_name="secretsmanager", region_name=self.region
            )
            return client
        except Exception as e:
            raise DependencyError(f"Failed to create secretsmanager client: {e}") from e

    def _get_application_secrets(self, secret_arn: str) -> dict[str, Any]:
        secrets = self._get_secret(secret_arn)
        result: dict[str, Any] = {}
        result["db_host"] = get_environment_variable("db_host", secrets)
        result["db_name"] = get_environment_variable("db_name", secrets)
        result["db_port"] = get_environment_variable("db_port", secrets)

        result["rds_secret_arn"] = get_environment_variable_safely(
            "rds_secret_arn", secrets
        )
        result["auth_secret_arn"] = get_environment_variable_safely(
            "auth_secret_arn", secrets
        )
        result["env_secret_arn"] = get_environment_variable_safely(
            "env_secret_arn", secrets
        )

        return result

    def _get_rds_secrets(self, secret_arn: str | None) -> dict[str, Any]:
        secrets = self._get_secret(secret_arn, version_stage="AWSPENDING")
        if secrets is None:
            secrets = self._get_secret(secret_arn)

        result: dict[str, Any] = {}
        result["db_username"] = get_environment_variable("username", secrets)
        result["db_password"] = get_environment_variable("password", secrets)
        return result

    def _get_auth_secrets(self, secret_arn: str | None) -> dict[str, Any]:
        secrets = self._get_secret(secret_arn) if secret_arn else None
        result: dict[str, Any] = {}
        logger.info("AUTH Secrets Loaded.")
        result["token"] = get_environment_variable("token", secrets)
        return result

    def _get_env_secrets(self, secret_arn: str | None) -> dict[str, Any]:
        secrets = self._get_secret(secret_arn) if secret_arn else None
        result: dict[str, Any] = {}
        return result

    def _get_secret(
        self, secret_arn: str | None, version_stage: str | None = None
    ) -> dict[str, Any] | None:
        if not secret_arn:
            return None

        try:
            kwargs: dict[str, Any] = {"SecretId": secret_arn}
            if version_stage is not None:
                kwargs["VersionStage"] = version_stage
            response = self.client.get_secret_value(**kwargs)
            secret_string = response.get("SecretString")
            secret_data = json.loads(str(secret_string))
            return dict(secret_data)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") == "ResourceNotFoundException":
                return None
            raise DependencyError(f"Secrets Manager error: {e}") from e
        except Exception as e:
            raise DependencyError(f"Secrets Manager error: {e}") from e

    def _get_secrets(self, secret_arn: str) -> Secrets:
        environment = get_environment_variable_safely("environment", None)
        is_pipeline = get_environment_variable_safely("pipeline", None)

        result: dict[str, Any] = {"environment": environment}

        result |= self._get_application_secrets(secret_arn)
        result |= self._get_rds_secrets(result["rds_secret_arn"])
        result |= self._get_env_secrets(result["env_secret_arn"])

        if is_pipeline is not None:
            # Local/CI: force DB host and still take auth token from the environment
            # (Secrets Manager auth ARN is not used in pipeline).
            result["db_host"] = "localhost"
        result |= self._get_auth_secrets(result["auth_secret_arn"])

        return Secrets(**result)
