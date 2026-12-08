"""Unit tests for Lambda event dispatch."""

from unittest.mock import MagicMock, patch

import pytest


@pytest.mark.unit
class TestLambdaHandler:
    @patch("app.handler")
    @patch("app.ensure_db_connection")
    def test_http_events_route_to_mangum(self, mock_ensure_db: MagicMock, mock_handler: MagicMock) -> None:
        from app import lambda_handler

        event = {"httpMethod": "GET", "path": "/health"}
        context = MagicMock()

        lambda_handler(event, context)

        mock_ensure_db.assert_called_once()
        mock_handler.assert_called_once_with(event, context)

    @patch("app.handle_events")
    def test_async_events_route_to_handler(self, mock_handle_events: MagicMock) -> None:
        from app import lambda_handler

        event = {
            "event_type": "async",
            "async_function": "app.api.events.sessions.handle_session_merchant_webhook",
            "params": {},
        }
        context = MagicMock()
        mock_handle_events.return_value = {"status": 200}

        result = lambda_handler(event, context)

        mock_handle_events.assert_called_once()
        assert result == {"status": 200}

    @patch("app.handle_events")
    def test_sync_events_route_to_handler(self, mock_handle_events: MagicMock) -> None:
        from app import lambda_handler

        event = {
            "event_type": "sync",
            "sync_function": "app.integration.bureau.some_handler",
        }
        context = MagicMock()

        lambda_handler(event, context)

        mock_handle_events.assert_called_once_with(
            event,
            context,
            "app.integration.bureau.some_handler",
        )

    @patch("app.handle_events")
    def test_invoke_events_route_to_handler(self, mock_handle_events: MagicMock) -> None:
        from app import lambda_handler

        event = {
            "event_type": "invoke",
            "invoke_function": "app.api.events.offers.handle_offer_webhook",
        }
        context = MagicMock()

        lambda_handler(event, context)

        mock_handle_events.assert_called_once_with(
            event,
            context,
            "app.api.events.offers.handle_offer_webhook",
        )

    @patch("app.importlib.import_module")
    def test_handle_events_imports_and_calls_target(self, mock_import_module: MagicMock) -> None:
        from app import handle_events

        mock_function = MagicMock(return_value="ok")
        mock_import_module.return_value = MagicMock(handle_session_merchant_webhook=mock_function)

        result = handle_events({}, None, "app.api.events.sessions.handle_session_merchant_webhook")

        assert result == "ok"
        mock_function.assert_called_once_with({})

    @patch("app.importlib.import_module")
    def test_handle_events_alerts_on_failure(self, mock_import_module: MagicMock) -> None:
        import app.utils.alerting as alerting_module
        from app import handle_events

        mock_function = MagicMock(side_effect=RuntimeError("boom"))
        mock_import_module.return_value = MagicMock(handle_session_merchant_webhook=mock_function)
        event = {
            "params": {
                "session_id": "11111111-1111-1111-1111-111111111111",
                "partner_id": "partner-1",
            }
        }

        with patch.object(alerting_module, "alert_orchestrator_failure", return_value=True) as mock_alert:
            with pytest.raises(RuntimeError, match="boom"):
                handle_events(event, None, "app.api.events.sessions.handle_session_merchant_webhook")

        mock_alert.assert_called_once()
        assert mock_alert.call_args.kwargs["operation"] == "async"
        assert mock_alert.call_args.kwargs["session_id"] == "11111111-1111-1111-1111-111111111111"
        assert mock_alert.call_args.kwargs["partner_id"] == "partner-1"
