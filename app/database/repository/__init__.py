from uuid import UUID
from pydantic import HttpUrl
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models.urls import URL


class RedirectURLRepository:
    def __init__(self, db: Session):
        self.db = db

    def create(self, short_code: str, redirect_url: HttpUrl, page_id: UUID) -> URL:
        url = URL(
            code=short_code,
            redirect_url=str(redirect_url),
            page_id=page_id,
        )
        self.db.add(url)
        self.db.commit()
        self.db.refresh(url)
        return url

    def get(self, code: str) -> URL | None:
        query = select(URL).where(URL.code == code)
        return self.db.execute(query).scalar_one_or_none()
