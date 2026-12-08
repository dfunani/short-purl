from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body
from pydantic import HttpUrl

from app.mapping.models.requests.shortener import URLShortenerRequest
from app.services.shortener import URLShortenerService

router = APIRouter(prefix="/v1/shortener", tags=["shortener"])


@router.post("/shorten")
def shorten_urls(
    urls: Annotated[
        dict[UUID, URLShortenerRequest],
        Body(
            examples=[
                {
                    "5744032e-b30d-413a-8407-9a961b5546cc": {
                        "url": "https://www.gotyme.co.za/offer/5744032e-b30d-413a-8407-9a961b5546cc",
                    }
                }
            ]
        ),
    ],
) -> dict[UUID, HttpUrl]:
    return URLShortenerService().shorten_urls(urls)
