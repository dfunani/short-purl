from uuid import UUID

from pydantic import HttpUrl

from app.mapping.models.requests.shortener import URLShortenerRequest


class URLShortenerService:
    def __init__(self):
        pass

    def shorten_urls(
        self, urls: dict[UUID, URLShortenerRequest]
    ) -> dict[UUID, HttpUrl]:
        return {offer_id: request.url for offer_id, request in urls.items()}

    def redirect_url(self, short_url: HttpUrl) -> HttpUrl:
        return short_url
