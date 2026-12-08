"""Unit tests for the health model and DB connectivity helper.

- HealthResponse runs a connectivity check on construction (when db_url is set).
- check_database_connectivity returns DISCONNECTED on any connection failure.
"""

from unittest.mock import MagicMock, Mock, patch

import pytest

from app.config import HEALTH_DB_TIMEOUT_SECONDS, SERVICE_NAME
from app.mapping.models.responses.health import HealthResponse
from app.mapping.types import DatabaseStatus, ServiceStatus
from app.utils.database import check_database_connectivity

MOCK_VERSION_TAG = "v2.3.0_20260227-153131_c727171"


@pytest.mark.unit
class TestHealthResponse:
    """HealthResponse model behaviour (connectivity check is patched)."""

    def test_connected_database(self) -> None:
        with (
            patch(
                "app.mapping.models.responses.health.check_database_connectivity",
                return_value=DatabaseStatus.CONNECTED,
            ),
            patch.dict("os.environ", {"VERSION": MOCK_VERSION_TAG}),
        ):
            response = HealthResponse(db_url="postgresql://u:p@localhost/db")

        assert response.database == DatabaseStatus.CONNECTED
        assert response.status == ServiceStatus.ACTIVE
        assert response.service == SERVICE_NAME
        assert response.version == MOCK_VERSION_TAG

    def test_disconnected_database(self) -> None:
        with patch(
            "app.mapping.models.responses.health.check_database_connectivity",
            return_value=DatabaseStatus.DISCONNECTED,
        ):
            response = HealthResponse(db_url="postgresql://u:p@localhost/db")

        assert response.database == DatabaseStatus.DISCONNECTED
        assert response.status == ServiceStatus.ACTIVE

    def test_no_db_url_skips_check(self) -> None:
        response = HealthResponse(db_url=None)
        assert response.database is None
        assert response.status == ServiceStatus.ACTIVE

    def test_blank_db_url_skips_check(self) -> None:
        response = HealthResponse(db_url="   ")
        assert response.database is None

    def test_version_defaults_when_env_missing(self) -> None:
        with (
            patch(
                "app.mapping.models.responses.health.check_database_connectivity",
                return_value=DatabaseStatus.CONNECTED,
            ),
            patch.dict("os.environ", {"VERSION": ""}),
        ):
            response = HealthResponse(db_url="postgresql://u:p@localhost/db")

        assert response.version == "Version Unknown"

    def test_connectivity_called_with_timeout(self) -> None:
        with patch(
            "app.mapping.models.responses.health.check_database_connectivity",
            return_value=DatabaseStatus.CONNECTED,
        ) as mocked:
            HealthResponse(db_url="postgresql://u:p@localhost/db")

        mocked.assert_called_once()
        args, kwargs = mocked.call_args
        assert args[0] == "postgresql://u:p@localhost/db"
        assert kwargs.get("timeout_seconds") == HEALTH_DB_TIMEOUT_SECONDS

    def test_model_dump_serialises_enums(self) -> None:
        with (
            patch(
                "app.mapping.models.responses.health.check_database_connectivity",
                return_value=DatabaseStatus.CONNECTED,
            ),
            patch.dict("os.environ", {"VERSION": MOCK_VERSION_TAG}),
        ):
            dumped = HealthResponse(db_url="postgresql://u:p@localhost/db").model_dump(mode="json")

        assert dumped["service"] == SERVICE_NAME
        assert dumped["version"] == MOCK_VERSION_TAG
        assert dumped["status"] == "ACTIVE"
        assert dumped["database"] == "CONNECTED"


@pytest.mark.unit
class TestCheckDatabaseConnectivity:
    """check_database_connectivity wraps engine errors into DISCONNECTED."""

    def _engine_raising(self, exc: BaseException) -> Mock:
        conn_cm = MagicMock()
        conn_cm.__enter__.side_effect = exc
        conn_cm.__exit__.return_value = False
        engine = Mock()
        engine.connect.return_value = conn_cm
        engine.dispose = Mock()
        return engine

    def test_operational_error_returns_disconnected(self) -> None:
        from sqlalchemy.exc import OperationalError as SAOperationalError

        engine = self._engine_raising(SAOperationalError("connection refused", None, BaseException()))
        with patch("app.utils.database.create_engine", return_value=engine):
            result = check_database_connectivity("postgresql://u:p@localhost/db")

        assert result == DatabaseStatus.DISCONNECTED
        engine.dispose.assert_called_once()

    def test_unexpected_exception_returns_disconnected(self) -> None:
        engine = self._engine_raising(ValueError("boom"))
        with patch("app.utils.database.create_engine", return_value=engine):
            result = check_database_connectivity("postgresql://u:p@localhost/db")

        assert result == DatabaseStatus.DISCONNECTED
        engine.dispose.assert_called_once()
