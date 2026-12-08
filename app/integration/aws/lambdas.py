import json
from typing import Any

import boto3

from app.utils import logger
from app.utils.exceptions import URLShortenerServiceError


class LambdaService:
    """Application's Lambda Service."""

    def __init__(self) -> None:
        self.logger = logger.with_context(
            service="LambdaService",
            operation="init",
        )
        self.client = boto3.client("lambda")

    def invoke_lambda_function_async(
        self, function_name: str, payload: dict[str, Any]
    ) -> None:
        """Invoke a Lambda function."""
        try:
            self.client.invoke(
                FunctionName=function_name,
                InvocationType="Event",
                Payload=json.dumps(payload),
            )
        except Exception as exc:
            raise URLShortenerServiceError(
                f"Error invoking Lambda function: {exc}"
            ) from exc

        logger.info(
            "Lambda function invoked",
            function_name=function_name,
            payload=json.dumps(payload),
        )

    def invoke_lambda_function_sync(
        self, function_name: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """Invoke a Lambda function synchronously."""
        try:
            response = self.client.invoke(
                FunctionName=function_name,
                InvocationType="RequestResponse",
                Payload=json.dumps(payload),
            )
        except Exception as exc:
            raise URLShortenerServiceError(
                f"Error invoking Lambda function: {exc}"
            ) from exc

        if "Payload" not in response:
            raise URLShortenerServiceError(
                f"No payload returned from Lambda function: {response}"
            )

        response_payload = response["Payload"].read()
        return json.loads(response_payload.decode("utf-8"))
