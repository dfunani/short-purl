"""Unit tests for app.config.secrets refresh behaviour."""

from unittest.mock import MagicMock, patch

import pytest

import app.config.secrets as secrets_module


@pytest.mark.unit
class TestRefreshAppSecrets:
    def test_refresh_app_secrets_updates_in_place(self) -> None:
        original = secrets_module.app_secrets
        new_secrets = MagicMock()
        new_secrets.model_dump.return_value = {"environment": "refreshed"}

        with patch.object(secrets_module, "init_secrets", return_value=new_secrets):
            secrets_module._last_refresh_monotonic = None
            result = secrets_module.refresh_app_secrets()

        assert result is original
        assert original.environment == "refreshed"

    def test_refresh_app_secrets_coalesces_within_interval(self) -> None:
        with patch.object(secrets_module, "init_secrets") as mock_init:
            secrets_module._last_refresh_monotonic = 999999.0
            with patch.object(secrets_module.time, "monotonic", return_value=1_000_000.0):
                result = secrets_module.refresh_app_secrets()

        mock_init.assert_not_called()
        assert result is secrets_module.app_secrets
