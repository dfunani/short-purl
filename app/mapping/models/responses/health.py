from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import URL

from app.config import HEALTH_DB_TIMEOUT_SECONDS, SERVICE_NAME, get_version_string
from app.mapping.types import DatabaseStatus, ServiceStatus
from app.utils.database import check_database_connectivity


class HealthResponse(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    status: ServiceStatus | None = None
    service: str = SERVICE_NAME
    version: str = Field(default_factory=get_version_string)
    database: DatabaseStatus | None = None
    db_url: str | URL | None = Field(default=None, exclude=True)

    def model_post_init(self, __context: Any) -> None:
        """Set service status, database connectivity result, and version (full tag string, no parsing)."""
        self.database = self._get_database_status()
        self.status = ServiceStatus.ACTIVE

    def _get_database_status(self) -> DatabaseStatus | None:
        """Run a connectivity check when ``db_url`` is set; skip for ``None`` or blank strings."""
        if self.db_url is None:
            return None
        if isinstance(self.db_url, str) and not self.db_url.strip():
            return None
        return check_database_connectivity(self.db_url, timeout_seconds=HEALTH_DB_TIMEOUT_SECONDS)


class VersionResponse(BaseModel):
    """Version response: same service/version source as HealthResponse (VERSION env)."""

    service: str = SERVICE_NAME
    version: str = Field(default_factory=get_version_string)
