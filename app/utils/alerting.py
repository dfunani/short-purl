"""S2O orchestrator Slack alert helpers (EventBridge emits)."""

from __future__ import annotations

from typing import Any

from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app.utils.exceptions import (
    URLShortenerServiceError,
    DependencyError,
)
from app.utils.logging import emit_url_shortener_failure, safe_emit_url_shortener_event

# Expected client / validation outcomes — do not spam Slack.
_SUPPRESSED_EXCEPTIONS: tuple[type[BaseException], ...] = (RequestValidationError,)

_OPERATION_DETAIL_TYPES: dict[str, tuple[str, str]] = {
    "http": ("S2OHTTPFailed", "HTTP request failed"),
    "async": ("S2OUnexpectedError", "Unhandled async Lambda failure"),
}


def partner_id_from_value(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return str(value)


def should_alert_exception(err: BaseException) -> bool:
    """Return False for expected client/validation errors (ticket AC: no spam)."""
    if isinstance(err, _SUPPRESSED_EXCEPTIONS):
        return False
    return not (isinstance(err, HTTPException) and err.status_code < 500)


def classify_url_shortener_error(
    err: Exception,
    *,
    operation: str | None = None,
) -> tuple[str, str, int | None]:
    """Return (detail_type, summary, status_code)."""
    status_code = getattr(err, "status_code", None)
    op = (operation or "").strip().lower()

    if op in _OPERATION_DETAIL_TYPES:
        detail_type, summary = _OPERATION_DETAIL_TYPES[op]
        return detail_type, summary, status_code

    if isinstance(err, URLShortenerServiceError):
        return "URLShortenerFailed", "URL Shortener service call failed", status_code
    if isinstance(err, DependencyError):
        return "URLShortenerDependencyFailed", "Upstream URL Shortener dependency unavailable", status_code
    return "URLShortenerUnexpectedError", "Unexpected URL Shortener failure", status_code


def alert_url_shortener_failure(
    err: Exception,
    *,
    operation: str | None = None,
    partner_id: str | None = None,
    session_id: str | None = None,
    summary: str | None = None,
    impact: str | None = None,
    recommended_action: str | None = None,
) -> bool:
    if not should_alert_exception(err):
        return False

    detail_type, default_summary, status_code = classify_url_shortener_error(
        err, operation=operation
    )
    return emit_url_shortener_failure(
        detail_type,
        err,
        partner_id=partner_id,
        operation=operation,
        summary=summary or default_summary,
        status_code=status_code,
        session_id=session_id,
        impact=impact
        or "S2O merchant journey may be blocked or stuck until this is resolved",
        recommended_action=recommended_action
        or "Check CloudWatch for this session_id/event_id and the named downstream service",
    )


def alert_db_auth_retry(*, detail: str | None = None) -> bool:
    """Medium — transient DB credential rotation race returning 503."""
    return safe_emit_url_shortener_event(
        "S2ODbAuthRetry",
        severity="medium",
        message=detail or "DB auth error on HTTP path; returning 503 Retry-After",
        operation="db_auth",
        title="DB Auth Retry",
        summary="Client asked to retry after RDS credential rotation race",
        impact="Brief 503s during secret rotation; usually self-heals on retry",
        recommended_action="If sustained, check RDS proxy / Secrets Manager rotation",
    )
