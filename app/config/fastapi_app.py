from fastapi import FastAPI

from app.api.endpoints import router as api_router
from app.api.pages import router as pages_router
from app.api.redirects import router as redirects_router
from app.utils import logger
from app.utils.exception_handlers import register_exception_handlers
from app.utils.middleware import LoggingMiddleware
from app.utils.swagger import override_openapi_schema, read_swagger_specification


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    logger.info("Starting the application")

    # Load OpenAPI specification for reference
    try:
        specification = read_swagger_specification("./app/api/swagger/swagger.yaml")
        logger.info("Loaded OpenAPI specification")
    except Exception as e:
        logger.warning(f"Could not load OpenAPI specification: {e}")
        specification = {}

    # Create FastAPI app with reduced internal logging
    app = FastAPI(
        title=specification.get("info", {}).get("title", "URL Shortener Service"),
        description=specification.get("info", {}).get(
            "description", "URL Shortener Service API"
        ),
        version=specification.get("info", {}).get("version", "1.0.0"),
        # Disable default exception logging - we handle it ourselves
        debug=False,
    )

    # Override FastAPI's auto-generated OpenAPI schema with the one from swagger.yaml
    if specification:
        override_openapi_schema(app, specification)

    # Register middleware
    logger.info("Registering middleware")
    app.add_middleware(LoggingMiddleware)
    logger.info("Middleware registered")

    # Register routers
    logger.info("Registering API routers")
    app.include_router(api_router)
    app.include_router(pages_router)
    app.include_router(redirects_router)
    logger.info("API routers registered")

    # Register exception handlers
    logger.info("Registering exception handlers")
    register_exception_handlers(app)
    logger.info("Exception handlers registered")

    # Ensure SQLite tables exist (e.g. urls) for local/dev without Alembic
    from app.database import init_db

    logger.info("Initializing database tables")
    init_db()
    logger.info("Database tables initialized")

    try:
        from app.config.secrets import app_secrets
        from app.utils.logging import configure_eventbridge_logging

        configure_eventbridge_logging(secrets=app_secrets)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"EventBridge alerting not configured: {e}")

    return app
