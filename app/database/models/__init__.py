from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, HttpUrl

from app.database.models.urls import URL

database: dict[str, "RedirectURL"] = {}


class RedirectURL(BaseModel):
    redirect_url: HttpUrl
    page_id: UUID
    created_at: datetime


__all__ = ["URL", "RedirectURL", "database"]
