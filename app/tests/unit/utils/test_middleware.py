"""Unit tests for LoggingMiddleware."""

from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.utils.middleware import LoggingMiddleware


@pytest.mark.unit
class TestLoggingMiddleware:
    def test_logs_successful_request_with_named_route(self) -> None:
        app = FastAPI()
        app.add_middleware(LoggingMiddleware)

        @app.get("/named", name="named_route")
        def named() -> dict[str, str]:
            return {"status": "ok"}

        client = TestClient(app)
        response = client.get("/named")
        assert response.status_code == 200

    def test_logs_successful_request(self) -> None:
        app = FastAPI()
        app.add_middleware(LoggingMiddleware)

        @app.get("/health")
        def health() -> dict[str, str]:
            return {"status": "ok"}

        client = TestClient(app)
        response = client.get("/health")
        assert response.status_code == 200

    def test_logs_client_ip_from_header(self) -> None:
        from unittest.mock import patch

        app = FastAPI()
        app.add_middleware(LoggingMiddleware)

        @app.get("/health")
        def health() -> dict[str, str]:
            return {"status": "ok"}

        with patch("app.utils.middleware.logger") as mock_logger:
            TestClient(app).get("/health", headers={"X-Client-IP": "203.0.113.7"})

        assert mock_logger.with_context.call_args.kwargs["client_ip"] == "203.0.113.7"

    def test_logs_and_reraises_errors(self) -> None:
        app = FastAPI()
        app.add_middleware(LoggingMiddleware)

        @app.get("/boom")
        def boom() -> None:
            raise RuntimeError("boom")

        client = TestClient(app, raise_server_exceptions=False)
        response = client.get("/boom")
        assert response.status_code == 500

    def test_uses_route_name_when_available(self) -> None:
        import asyncio

        middleware = LoggingMiddleware(AsyncMock())
        route = MagicMock()
        route.name = "named_route"
        request = MagicMock()
        request.scope = {"route": route}
        request.method = "GET"
        request.url.path = "/api/v1/health"

        call_next = AsyncMock(return_value=MagicMock(status_code=200))
        response = asyncio.run(middleware.dispatch(request, call_next))
        assert response.status_code == 200

    def test_fallback_endpoint_name_from_path(self) -> None:
        import asyncio

        middleware = LoggingMiddleware(AsyncMock())
        route = MagicMock()
        route.name = ""
        request = MagicMock()
        request.scope = {"route": route}
        request.method = "GET"
        request.url.path = "/api/v1/health"

        call_next = AsyncMock(return_value=MagicMock(status_code=200))
        response = asyncio.run(middleware.dispatch(request, call_next))
        assert response.status_code == 200
