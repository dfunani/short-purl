"""EventBridge alerting for FAAS URL Shortener.

Mirrors the faas-partner / outbound-messenger emit contract so EventBridge bus
templates can forward a stable detail schema to ``faas-slack-notifier``.
Webhook URLs are injected by the bus input transformer — never by this service.
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

import boto3

if TYPE_CHECKING:
    from app.mapping.models.secrets import Secrets

SERVICE_SOURCE = "faas-url-shortener-api"
CLOUDWATCH_NAMESPACE = "faas-url-shortener"


def _safe_serialize(obj: Any) -> object:
    if isinstance(obj, dict):
        return {str(k): _safe_serialize(v) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_safe_serialize(item) for item in obj]
    if isinstance(obj, str | int | float | bool | type(None)):
        return obj
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if isinstance(obj, set):
        return [_safe_serialize(item) for item in obj]
    return str(obj)


class EventBridgeHandler:
    """Send structured failure events to the FAAS URL Shortener EventBridge bus."""

    def __init__(
        self,
        bus_name: str | None = None,
        source: str = SERVICE_SOURCE,
        region: str = "eu-west-1",
    ) -> None:
        self.bus_name = bus_name
        self.source = source
        self.region = region
        self._client = None
        self._cw_client = None
        self._enabled = bus_name is not None

    def _get_client(self):
        if self._client is None:
            session = boto3.session.Session()
            self._client = session.client(
                service_name="events", region_name=self.region
            )
        return self._client

    def _get_cloudwatch_client(self):
        if self._cw_client is None:
            session = boto3.session.Session()
            self._cw_client = session.client(
                service_name="cloudwatch", region_name=self.region
            )
        return self._cw_client

    def _record_delivery_failure(self, detail_type: str) -> None:
        try:
            self._get_cloudwatch_client().put_metric_data(
                Namespace=CLOUDWATCH_NAMESPACE,
                MetricData=[
                    {
                        "MetricName": "EventBridgeDeliveryFailure",
                        "Dimensions": [
                            {"Name": "DetailType", "Value": detail_type or "Unknown"}
                        ],
                        "Value": 1,
                        "Unit": "Count",
                    }
                ],
            )
        except Exception as e:  # noqa: BLE001
            print(
                f"[EventBridge] Failed to record delivery-failure metric: {type(e).__name__}: {e}",
                file=sys.stderr,
            )

    def send_custom_event(self, detail_type: str, detail: dict[str, Any]) -> bool:
        if not self._enabled:
            return False

        try:
            client = self._get_client()
            response = client.put_events(
                Entries=[
                    {
                        "Source": self.source,
                        "DetailType": detail_type,
                        "Detail": json.dumps(_safe_serialize(detail), default=str),
                        "EventBusName": self.bus_name,
                    }
                ]
            )
            failed_count = response.get("FailedEntryCount", 0)
            if failed_count > 0:
                print(
                    f"[EventBridge] Failed to deliver custom event: {response.get('Entries', [])}",
                    file=sys.stderr,
                )
                self._record_delivery_failure(detail_type)
                return False
            return True
        except Exception as e:  # noqa: BLE001
            print(
                f"[EventBridge] Exception sending custom event: {type(e).__name__}: {e}",
                file=sys.stderr,
            )
            self._record_delivery_failure(detail_type)
            return False


_eventbridge_handler: EventBridgeHandler | None = None


def get_eventbridge_handler() -> EventBridgeHandler | None:
    return _eventbridge_handler


def send_custom_event(detail_type: str, detail: dict[str, Any]) -> bool:
    handler = get_eventbridge_handler()
    if handler is None:
        return False
    return handler.send_custom_event(detail_type, detail)


def _resolve_env() -> str:
    return (
        os.getenv("ENV")
        or os.getenv("ENVIRONMENT")
        or os.getenv("environment")
        or "unknown"
    )


def severity_from_status_code(status_code: int | None) -> str:
    if status_code is not None and 400 <= status_code < 500:
        return "medium"
    if status_code is not None and 500 <= status_code < 600:
        return "high"
    return "critical"


def emit_url_shortener_event(
    detail_type: str,
    severity: str,
    message: str,
    *,
    partner_id: str | None = None,
    operation: str | None = None,
    event_id: str | None = None,
    service: str = SERVICE_SOURCE,
    env: str | None = None,
    title: str | None = None,
    summary: str | None = None,
    impact: str | None = None,
    recommended_action: str | None = None,
    **extra: Any,
) -> bool:
    """Emit a structured URL Shortener event matching the slack-notifier schema."""
    detail: dict[str, Any] = {
        "service": service,
        "env": env or _resolve_env(),
        "severity": severity,
        "event_id": event_id or str(uuid.uuid4()),
        "message": message,
        "partner_id": partner_id or "N/A",
        "title": title or "",
        "summary": summary or "",
        "impact": impact or "",
        "recommended_action": recommended_action or "",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if operation:
        detail["operation"] = operation
    detail.update({k: v for k, v in extra.items() if v not in (None, "")})
    return send_custom_event(detail_type, detail)


def safe_emit_url_shortener_event(*args: Any, **kwargs: Any) -> bool:
    """Emit without raising — safe to call inside ``except`` blocks."""
    try:
        return emit_url_shortener_event(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001  # pragma: no cover - defensive
        print(
            f"[EventBridge] safe_emit_url_shortener_event swallowed exception: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return False


def emit_url_shortener_failure(
    detail_type: str,
    err: Exception,
    *,
    partner_id: str | None = None,
    operation: str | None = None,
    summary: str | None = None,
    status_code: int | None = None,
    unexpected_message: str | None = None,
    session_id: str | None = None,
    impact: str | None = None,
    recommended_action: str | None = None,
) -> bool:
    """Preferred call-site helper for URL Shortener failures."""
    from app.utils.exceptions import URLShortenerServiceError

    resolved_status = status_code
    if resolved_status is None:
        resolved_status = getattr(err, "status_code", None)

    if isinstance(err, URLShortenerServiceError):
        severity = severity_from_status_code(resolved_status or 500)
        message = str(err)
        title = type(err).__name__
    else:
        severity = "critical"
        message = unexpected_message or f"Unexpected error: {err}"
        title = "Unexpected Error"

    return safe_emit_url_shortener_event(
        detail_type,
        severity=severity,
        message=message,
        partner_id=partner_id,
        operation=operation,
        title=title,
        summary=summary,
        impact=impact,
        recommended_action=recommended_action,
        session_id=session_id,
    )


def configure_eventbridge_handler(
    secrets: Secrets | None = None,
    bus_name: str | None = None,
) -> EventBridgeHandler:
    """Configure the global EventBridge handler after secrets load."""
    global _eventbridge_handler

    if secrets is not None:
        bus_name = bus_name or getattr(secrets, "eventbridge_bus_name", None)

    _eventbridge_handler = EventBridgeHandler(
        bus_name=bus_name,
        source=SERVICE_SOURCE,
        region="eu-west-1",
    )
    return _eventbridge_handler


def configure_eventbridge_logging(
    secrets: Any | None = None,
    bus_name: str | None = None,
) -> EventBridgeHandler | None:
    """Enable EventBridge emits when ``eventbridge_bus_name`` is configured."""
    if secrets is not None:
        bus_name = bus_name or getattr(secrets, "eventbridge_bus_name", None)

    if bus_name is None:
        from app.utils import logger

        logger.info("EventBridge bus name not configured - Slack alerting disabled")
        return None

    handler = configure_eventbridge_handler(secrets=secrets, bus_name=bus_name)
    from app.utils import logger

    logger.info(
        "EventBridge alerting configured",
        bus=bus_name,
        source=SERVICE_SOURCE,
    )
    return handler
