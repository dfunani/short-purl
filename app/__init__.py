import importlib
from typing import Any

from mangum import Mangum

from app.config.fastapi_app import create_app
from app.database import engine
from app.database.connection_resilience import (
    ensure_db_connection,
    with_db_secret_refresh_retry,
)
from app.utils import logger

app = create_app()
handler = Mangum(app, lifespan="off")


def handle_events(event: Any, _: Any, handler_location: str) -> Any:
    """Handle events from the Lambda Invocation."""

    module_name, function_name = handler_location.rsplit(".", 1)

    logger.info(f"Invoking lambda function: {module_name}.{function_name}")

    module = importlib.import_module(module_name)
    function = getattr(module, function_name)

    try:
        return function(event)
    except Exception as exc:
        from app.utils.alerting import alert_url_shortener_failure

        alert_url_shortener_failure(
            exc,
            operation="async",
            summary=f"Unhandled failure in {handler_location}",
        )
        raise


@with_db_secret_refresh_retry
def _dispatch(event: Any, context: Any) -> bool | Any | None:
    """Route a Lambda event to the async handler or Mangum (HTTP)."""
    event_type = event.get("event_type")

    match event_type:
        case "async":
            function_name = event.get("async_function")
            return handle_events(event, context, function_name)
        case "sync":
            function_name = event.get("sync_function")
            return handle_events(event, context, function_name)
        case "invoke":
            function_name = event.get("invoke_function")
            return handle_events(event, context, function_name)
        case _:
            ensure_db_connection(engine)
            return handler(event, context)  # type: ignore


def lambda_handler(event: dict[str, Any], context: dict[str, Any]) -> bool | Any | None:
    """
    AWS Lambda handler for FastAPI application.
    Uses Mangum for HTTP events from API Gateway, handles async events separately.
    """

    event_type = event.get("event_type")
    logger.info("Lambda handler invoked", event_type=event_type)

    return _dispatch(event, context)
