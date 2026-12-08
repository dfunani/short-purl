"""Unit tests for FastAPI application factory."""

from unittest.mock import patch

import pytest
from fastapi import FastAPI


@pytest.mark.unit
class TestCreateApp:
    @patch("app.config.fastapi_app.read_swagger_specification")
    def test_create_app_loads_swagger_specification(self, mock_read_spec) -> None:
        from app.config.fastapi_app import create_app

        mock_read_spec.return_value = {
            "info": {"title": "Test API", "description": "desc", "version": "2.0.0"},
            "paths": {},
        }

        app = create_app()

        assert isinstance(app, FastAPI)
        assert app.title == "Test API"
        mock_read_spec.assert_called_once()

    @patch("app.config.fastapi_app.read_swagger_specification", side_effect=OSError("missing file"))
    def test_create_app_handles_missing_swagger(self, mock_read_spec) -> None:
        from app.config.fastapi_app import create_app

        app = create_app()

        assert isinstance(app, FastAPI)
        assert app.title == "Orchestrator Service"

    @patch("app.utils.logging.configure_eventbridge_logging", side_effect=RuntimeError("no bus"))
    @patch("app.config.fastapi_app.read_swagger_specification", return_value={"info": {}, "paths": {}})
    def test_create_app_continues_when_eventbridge_setup_fails(
        self,
        _mock_read_spec,
        mock_configure,
    ) -> None:
        from app.config.fastapi_app import create_app

        app = create_app()

        assert isinstance(app, FastAPI)
        mock_configure.assert_called_once()
