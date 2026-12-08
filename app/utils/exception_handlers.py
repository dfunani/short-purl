"""FastAPI exception handlers for error responses."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, OperationalError
from starlette.exceptions import HTTPException

from app.database.connection_resilience import is_auth_error
from app.utils import logger
from app.utils.alerting import alert_db_auth_retry, alert_url_shortener_failure
from app.utils.exceptions import URLShortenerServiceError


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Handle HTTP exceptions."""
    logger.error(f"HTTP exception: {exc.status_code} - {exc.detail}")
    alert_url_shortener_failure(exc, operation="http")
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": f"HTTP {exc.status_code}", "message": exc.detail},
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Handle request validation errors."""
    errors = exc.errors()
    logger.error(
        "Validation error",
        path=str(request.url.path),
        error_count=len(errors),
        fields=[list(err.get("loc", ())) for err in errors],
    )
    return JSONResponse(
        status_code=422,
        content={
            "error": "Validation error",
            "message": "Invalid request parameters",
            "details": errors,
        },
    )


async def orchestrator_service_exception_handler(
    request: Request, exc: URLShortenerServiceError
) -> JSONResponse:
    """Handle URLShortenerServiceError exceptions."""
    logger.error(f"URLShortenerServiceError: {exc}")
    alert_url_shortener_failure(exc, operation="http")
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": str(exc.__class__.__name__), "message": str(exc)},
    )


async def db_auth_retry_exception_handler(
    request: Request, exc: OperationalError | DBAPIError
) -> JSONResponse:
    """Rare-race fallback: auth failure after a passing pre-flight -> 503 Retry-After."""
    if not is_auth_error(exc):
        raise exc
    logger.warning(
        "Returning 503 Retry-After for DB auth error on HTTP path; client should re-issue the request"
    )
    alert_db_auth_retry()
    return JSONResponse(
        status_code=503,
        content={
            "error": "Service temporarily unavailable",
            "message": "Please retry after 1 second.",
        },
        headers={"Retry-After": "1"},
    )


async def general_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected errors."""
    logger.error(f"Unexpected error: {exc}")
    alert_url_shortener_failure(exc, operation="http")
    return JSONResponse(
        status_code=500,
        content={
            "error": "An unexpected error occurred.",
            "message": "We apologize for the inconvenience. Our team has been notified of the issue and is working to resolve it.",
        },
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register all exception handlers with the FastAPI application."""
    app.add_exception_handler(HTTPException, http_exception_handler)  # type: ignore
    app.add_exception_handler(
        RequestValidationError,
        validation_exception_handler,  # type: ignore
    )  # type: ignore
    app.add_exception_handler(
        URLShortenerServiceError,
        orchestrator_service_exception_handler,  # type: ignore
    )  # type: ignore
    app.add_exception_handler(OperationalError, db_auth_retry_exception_handler)  # type: ignore
    app.add_exception_handler(DBAPIError, db_auth_retry_exception_handler)  # type: ignore
    app.add_exception_handler(Exception, general_exception_handler)  # type: ignore
