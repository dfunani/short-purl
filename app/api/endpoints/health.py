from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.engine import URL

from app.mapping.models.responses.health import HealthResponse, VersionResponse
from app.mapping.models.responses.openapi import OpenAPISpecifications
from app.mapping.models.responses.info import ServiceInfoResponse
from app.utils.database import get_health_database_uri

router = APIRouter(tags=["health"])


@router.get("/info", summary="Get FAAS Statement-to-Offer Service Information")
def service_check() -> ServiceInfoResponse:
    """Returns basic information about the FAAS Statement-to-Offer Service including service name and version."""
    return ServiceInfoResponse()


@router.get("/version")
def get_application_version() -> VersionResponse:
    """Version check. Version from VERSION env."""
    return VersionResponse()


@router.get("/health")
def get_application_health(
    db_url: Annotated[str | URL, Depends(get_health_database_uri)],
) -> HealthResponse:
    """Standard health check. Returns status, service, version, database in body."""
    return HealthResponse(db_url=db_url)


@router.get("/openapi")
def get_application_openapi() -> dict[str, Any]:
    """OpenAPI specification check."""
    openapi = OpenAPISpecifications()
    return openapi.specifications
