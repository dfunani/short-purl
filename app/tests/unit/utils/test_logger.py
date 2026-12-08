"""Unit tests for OrchestratorLogger formatting."""

import json
from unittest.mock import patch

import pytest

from app.utils.logger import OrchestratorLogger


@pytest.mark.unit
class TestOrchestratorLogger:
    def test_development_human_readable_format(self) -> None:
        with patch.dict("os.environ", {"ENVIRONMENT": "development", "LOG_LEVEL": "INFO"}):
            log = OrchestratorLogger("test-logger", {"service": "unit"})
            message = log._format_message("INFO", "hello", status_code=200)

        assert "hello" in message
        assert "status_code=200" in message

    def test_production_json_format(self) -> None:
        with patch.dict("os.environ", {"ENVIRONMENT": "production", "LOG_LEVEL": "INFO"}):
            log = OrchestratorLogger("test-logger", {"service": "unit"})
            message = log._format_message("INFO", "hello", status_code=200)
            payload = json.loads(message)

        assert payload["message"] == "hello"
        assert payload["status_code"] == "200"
        assert payload["service"] == "unit"

    def test_with_context_merges_fields(self) -> None:
        base = OrchestratorLogger("test-logger", {"a": 1})
        child = base.with_context(b=2)
        assert child.context == {"a": 1, "b": 2}

    def test_production_handler_setup(self) -> None:
        with patch.dict("os.environ", {"ENVIRONMENT": "production", "LOG_LEVEL": "DEBUG"}):
            log = OrchestratorLogger("fresh-production-logger")
            log.critical("shutdown")

        assert log.logger.handlers
