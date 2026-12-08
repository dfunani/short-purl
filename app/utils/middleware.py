"""FastAPI middleware for request/response logging and Flask app context."""

import time
from typing import Any

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.utils import logger


class LoggingMiddleware(BaseHTTPMiddleware):
    """Middleware to automatically log all HTTP requests and responses."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        """Process request and log before/after."""
        start_time = time.time()

        # Try to get route name from FastAPI route (if available)
        route = request.scope.get("route")
        if route and hasattr(route, "name") and route.name:
            endpoint_name = route.name
        else:
            # Fallback: extract from URL path (e.g., "health" from "/template/api/v1/health")
            endpoint_name = request.url.path.split("/")[-1] or "root"

        # Create context logger. client forwards the end user's IP in
        # X-Client-IP; without it we only see the internal hop.
        context_logger = logger.with_context(
            endpoint=endpoint_name,
            method=request.method,
            path=request.url.path,
            operation=f"{endpoint_name}_request",
            client_ip=request.headers.get("x-client-ip"),
        )

        try:
            # Process request
            response: Response = await call_next(request)

            # Calculate duration
            process_time = time.time() - start_time

            # Log successful response
            context_logger.info(
                f"{endpoint_name} completed",
                status_code=response.status_code,
                duration_ms=round(process_time * 1000, 2),
            )

            return response

        except Exception as e:
            # Calculate duration even on error
            process_time = time.time() - start_time

            # Log error
            context_logger.error(
                f"{endpoint_name} endpoint failed",
                error_code=type(e).__name__,
                error_details=str(e),
                duration_ms=round(process_time * 1000, 2),
                operation=f"{endpoint_name}_error",
            )
            # Re-raise to let FastAPI handle it
            raise
