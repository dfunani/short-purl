"""Unit tests for health/info/version/openapi endpoints.

These endpoints are version-agnostic (mounted at the service root), so they are
not nested under v1/v2.
"""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import create_app
from app.config import SERVICE_NAME

# Full deployment tag format (versioned) used as mock VERSION in tests
MOCK_VERSION_TAG = "v2.3.0_20260227-153131_c727171"
INFO_SERVICE_NAME = "FAAS Statement-to-Offer Orchestrator"


@pytest.mark.unit
class TestHealthEndpoints:
    """Test class for health check endpoints"""

    @pytest.fixture
    def test_app(self) -> FastAPI:
        """Create the FastAPI application under test."""
        return create_app()

    @pytest.fixture
    def client(self, test_app: FastAPI) -> TestClient:
        """Create a FastAPI test client"""
        return TestClient(test_app)

    def test_service_info_endpoint(self, client: TestClient) -> None:
        """GET /orchestrator/info returns service information."""
        response = client.get("/orchestrator/info")

        assert response.status_code == 200
        data = response.json()
        assert data["service"] == INFO_SERVICE_NAME
        assert "version" in data
        assert "features" in data

    def test_version_endpoint(self, client: TestClient) -> None:
        """GET /orchestrator/version returns service + version from VERSION env."""
        with patch.dict("os.environ", {"VERSION": MOCK_VERSION_TAG}):
            response = client.get("/orchestrator/version")

        assert response.status_code == 200
        data = response.json()
        assert data["service"] == SERVICE_NAME
        assert data["version"] == MOCK_VERSION_TAG

    def test_health_check_endpoint_connected(self, client: TestClient) -> None:
        """Health check with a connected database.

        The health endpoint derives its DB URL from ``app_secrets`` (populated
        from ``test.env``), so we only need to stub the connectivity check.
        """
        from app.mapping.types import DatabaseStatus

        with (
            patch(
                "app.mapping.models.responses.health.check_database_connectivity",
                return_value=DatabaseStatus.CONNECTED,
            ),
            patch.dict("os.environ", {"VERSION": MOCK_VERSION_TAG}),
        ):
            response = client.get("/orchestrator/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ACTIVE"
        assert data["service"] == SERVICE_NAME
        assert data["database"] == "CONNECTED"
        assert data["version"] == MOCK_VERSION_TAG

    def test_health_check_endpoint_disconnected(self, client: TestClient) -> None:
        """Health check with a disconnected database still returns ACTIVE."""
        from app.mapping.types import DatabaseStatus

        with patch(
            "app.mapping.models.responses.health.check_database_connectivity",
            return_value=DatabaseStatus.DISCONNECTED,
        ):
            response = client.get("/orchestrator/health")

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ACTIVE"
        assert data["database"] == "DISCONNECTED"

    @patch("app.mapping.models.responses.openapi.yaml.safe_load")
    def test_openapi_endpoint(self, mock_yaml_load: MagicMock, client: TestClient) -> None:
        """GET /orchestrator/openapi returns the OpenAPI specification."""
        mock_yaml_load.return_value = {
            "openapi": "3.0.3",
            "info": {
                "title": "FAAS Statement-to-Offer Orchestrator API",
                "version": "1.0.0",
            },
            "paths": {"/orchestrator/health": {"get": {}}},
        }

        response = client.get("/orchestrator/openapi")

        assert response.status_code == 200
        data = response.json()
        assert data["openapi"] == "3.0.3"
        assert data["info"]["title"] == "FAAS Statement-to-Offer Orchestrator API"
        assert "paths" in data
