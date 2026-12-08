from typing import Any

import yaml  # type: ignore [import-untyped]
from fastapi import FastAPI


def read_swagger_specification(file_path: str) -> dict[str, Any]:
    """Read swagger specification from file"""
    with open(file_path) as file:
        apispec = yaml.safe_load(file)

    # Remove security requirements for local development
    # This allows testing endpoints without authentication
    for path in apispec["paths"]:
        for method in apispec["paths"][path]:
            if apispec["paths"][path][method].get("security", None):
                apispec["paths"][path][method].pop("security")

    return dict(apispec)


def override_openapi_schema(app: FastAPI, specification: dict[str, Any]) -> None:
    """
    Override FastAPI's auto-generated OpenAPI schema with a custom specification.

    Args:
        app: FastAPI application instance
        specification: OpenAPI specification dictionary
    """

    def custom_openapi() -> dict[str, Any]:
        """Return the custom OpenAPI schema, caching it on the app instance."""
        if app.openapi_schema:
            return app.openapi_schema
        app.openapi_schema = specification
        return app.openapi_schema

    app.openapi = custom_openapi  # type: ignore
