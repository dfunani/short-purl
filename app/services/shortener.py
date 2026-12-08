from datetime import datetime
import secrets
import string
from uuid import UUID

from pydantic import HttpUrl
from sqlalchemy.orm import Session

from app.database.models import RedirectURL
from app.database.repository import RedirectURLRepository
from app.mapping.models.requests.shortener import URLShortenerRequest


class URLShortenerService:
    _SHORT_URL_LENGTH = 8
    _BASE_URL = "http://localhost:8000"

    def __init__(self, db: Session):
        self._repository = RedirectURLRepository(db)

    def shorten_urls(
        self, urls: dict[UUID, URLShortenerRequest]
    ) -> dict[UUID, dict[str, str | HttpUrl]]:
        short_urls = {
            offer_id: self.generate_redirect_url(offer_id, url.url)[offer_id]
            for offer_id, url in urls.items()
        }

        for offer_id, url in short_urls.items():
            self._repository.create(
                str(url["short_code"]), HttpUrl(str(url["redirect_url"])), offer_id
            )
        return short_urls

    def get_redirect_url(self, short_code: str) -> RedirectURL | None:
        redirect_url = self._repository.get(short_code)
        if redirect_url is None:
            return None
        return RedirectURL(
            redirect_url=HttpUrl(str(redirect_url.redirect_url)),
            page_id=UUID(str(redirect_url.page_id)),
            created_at=datetime.fromisoformat(str(redirect_url.created_at)),
        )

    def generate_redirect_url(
        self, offer_id: UUID, url: HttpUrl
    ) -> dict[UUID, dict[str, str | HttpUrl]]:
        code = self.generate_short_code()
        return {
            offer_id: {
                "short_code": code,
                "short_url": HttpUrl(f"{self._BASE_URL}/{code}"),
                "redirect_url": url,
            }
        }

    def generate_short_code(self) -> str:
        return "".join(
            secrets.choice(string.ascii_letters + string.digits)
            for _ in range(self._SHORT_URL_LENGTH)
        )
