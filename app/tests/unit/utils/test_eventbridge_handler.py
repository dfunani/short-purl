"""Unit tests for S2O EventBridge alerting helpers."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.utils.exceptions import OrchestratorServiceError, OTPServiceError
from app.utils.logging.eventbridge_handler import (
    EventBridgeHandler,
    _safe_serialize,
    configure_eventbridge_handler,
    configure_eventbridge_logging,
    emit_s2o_event,
    emit_s2o_failure,
    severity_from_status_code,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (400, "medium"),
        (422, "medium"),
        (500, "high"),
        (503, "high"),
        (None, "critical"),
        (200, "critical"),
    ],
)
def test_severity_from_status_code(status: int | None, expected: str) -> None:
    assert severity_from_status_code(status) == expected


def test_safe_serialize_nested_and_special_types() -> None:
    serialized = _safe_serialize(
        {
            "a": b"bytes",
            "b": {1, 2},
            "c": (True, None),
            "d": object(),
        }
    )
    assert serialized["a"] == "bytes"
    assert sorted(serialized["b"]) == [1, 2]
    assert serialized["c"] == [True, None]
    assert isinstance(serialized["d"], str)


def test_emit_s2o_event_stable_schema() -> None:
    handler = EventBridgeHandler(bus_name="faas-notification-uat")
    with (
        patch.object(handler, "send_custom_event", return_value=True) as mock_send,
        patch(
            "app.utils.logging.eventbridge_handler.get_eventbridge_handler",
            return_value=handler,
        ),
    ):
        assert emit_s2o_event(
            "S2OEvaluationFailed",
            severity="high",
            message="Databricks job trigger failed",
            operation="evaluate",
            summary="Evaluation could not start",
            session_id="11111111-1111-1111-1111-111111111111",
        )

    detail = mock_send.call_args.args[1]
    assert detail["service"] == "faas-s2o-orchestrator-api"
    assert detail["partner_id"] == "N/A"
    assert detail["title"] == ""
    assert detail["summary"] == "Evaluation could not start"
    assert detail["impact"] == ""
    assert detail["recommended_action"] == ""
    assert detail["operation"] == "evaluate"
    assert detail["session_id"] == "11111111-1111-1111-1111-111111111111"
    assert mock_send.call_args.args[0] == "S2OEvaluationFailed"


def test_emit_s2o_failure_service_error() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    with (
        patch.object(handler, "send_custom_event", return_value=True) as mock_send,
        patch(
            "app.utils.logging.eventbridge_handler.get_eventbridge_handler",
            return_value=handler,
        ),
    ):
        emit_s2o_failure(
            "S2OOtpFailed",
            OTPServiceError("OTP service returned 503"),
            operation="otp_send",
            summary="OTP provider call failed",
        )

    detail = mock_send.call_args.args[1]
    assert detail["severity"] == "high"
    assert detail["title"] == "OTPServiceError"
    assert "OTP service" in detail["message"]


def test_emit_s2o_failure_unexpected() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    with (
        patch.object(handler, "send_custom_event", return_value=True) as mock_send,
        patch(
            "app.utils.logging.eventbridge_handler.get_eventbridge_handler",
            return_value=handler,
        ),
    ):
        emit_s2o_failure(
            "S2OUnexpectedError",
            RuntimeError("boom"),
            operation="async",
            summary="unhandled",
        )

    detail = mock_send.call_args.args[1]
    assert detail["severity"] == "critical"
    assert detail["title"] == "Unexpected Error"


def test_configure_eventbridge_handler_from_secrets() -> None:
    secrets = MagicMock()
    secrets.eventbridge_bus_name = "faas-notification-uat"
    handler = configure_eventbridge_handler(secrets=secrets)
    assert handler.bus_name == "faas-notification-uat"
    assert handler.source == "faas-s2o-orchestrator-api"
    assert handler._enabled is True
    # Avoid leaking a live handler into later tests.
    import app.utils.logging.eventbridge_handler as eb

    eb._eventbridge_handler = None


def test_send_custom_event_disabled_without_bus() -> None:
    handler = EventBridgeHandler(bus_name=None)
    assert handler.send_custom_event("Error", {"message": "x"}) is False


def test_send_custom_event_failed_entry_count_returns_false() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    mock_client = MagicMock()
    mock_client.put_events.return_value = {"FailedEntryCount": 1, "Entries": [{"ErrorCode": "x"}]}
    with (
        patch.object(handler, "_get_client", return_value=mock_client),
        patch.object(handler, "_record_delivery_failure") as mock_record,
    ):
        assert handler.send_custom_event("Error", {"message": "x"}) is False
    mock_record.assert_called_once_with("Error")


def test_send_custom_event_success_returns_true() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    mock_client = MagicMock()
    mock_client.put_events.return_value = {"FailedEntryCount": 0, "Entries": [{}]}
    with patch.object(handler, "_get_client", return_value=mock_client):
        assert handler.send_custom_event("Error", {"message": "x"}) is True


def test_send_custom_event_exception_records_failure() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    with (
        patch.object(handler, "_get_client", side_effect=RuntimeError("aws down")),
        patch.object(handler, "_record_delivery_failure") as mock_record,
    ):
        assert handler.send_custom_event("Error", {"message": "x"}) is False
    mock_record.assert_called_once_with("Error")


def test_get_clients_lazy_init() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    mock_session = MagicMock()
    mock_events = MagicMock()
    mock_cw = MagicMock()
    mock_session.client.side_effect = [mock_events, mock_cw]
    with patch("app.utils.logging.eventbridge_handler.boto3.session.Session", return_value=mock_session):
        assert handler._get_client() is mock_events
        assert handler._get_client() is mock_events
        assert handler._get_cloudwatch_client() is mock_cw
        assert handler._get_cloudwatch_client() is mock_cw
    assert mock_session.client.call_count == 2


def test_record_delivery_failure_swallows_metric_errors() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    mock_cw = MagicMock()
    mock_cw.put_metric_data.side_effect = RuntimeError("cw down")
    with patch.object(handler, "_get_cloudwatch_client", return_value=mock_cw):
        handler._record_delivery_failure("S2OUnexpectedError")


def test_send_custom_event_module_helpers() -> None:
    from app.utils.logging import eventbridge_handler as eb

    with patch.object(eb, "get_eventbridge_handler", return_value=None):
        assert eb.send_custom_event("x", {}) is False

    handler = EventBridgeHandler(bus_name="bus")
    with (
        patch.object(eb, "get_eventbridge_handler", return_value=handler),
        patch.object(handler, "send_custom_event", return_value=True) as mock_send,
    ):
        assert eb.send_custom_event("Error", {"message": "x"}) is True
    mock_send.assert_called_once()


def test_emit_s2o_failure_uses_status_code_override() -> None:
    handler = EventBridgeHandler(bus_name="bus")
    with (
        patch.object(handler, "send_custom_event", return_value=True) as mock_send,
        patch(
            "app.utils.logging.eventbridge_handler.get_eventbridge_handler",
            return_value=handler,
        ),
    ):
        emit_s2o_failure(
            "S2ODependencyFailed",
            OrchestratorServiceError("downstream down"),
            status_code=503,
            operation="crm",
        )

    assert mock_send.call_args.args[1]["severity"] == "high"


def test_configure_eventbridge_logging_without_bus() -> None:
    secrets = MagicMock()
    secrets.eventbridge_bus_name = None
    assert configure_eventbridge_logging(secrets=secrets) is None


def test_configure_eventbridge_logging_with_bus() -> None:
    secrets = MagicMock()
    secrets.eventbridge_bus_name = "faas-notification-uat"
    with patch(
        "app.utils.logging.eventbridge_handler.configure_eventbridge_handler",
        return_value=EventBridgeHandler(bus_name="faas-notification-uat"),
    ) as mock_configure:
        handler = configure_eventbridge_logging(secrets=secrets)
    assert handler is not None
    mock_configure.assert_called_once()
    import app.utils.logging.eventbridge_handler as eb

    eb._eventbridge_handler = None
