from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Path
from pydantic import HttpUrl
from sqlalchemy.orm import Session

from app.database import get_db
from app.mapping.models.requests.shortener import URLShortenerRequest
from app.services.shortener import URLShortenerService

router = APIRouter(tags=["shortener"])


def get_shortener_service(db: Session = Depends(get_db)) -> URLShortenerService:
    return URLShortenerService(db)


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
    shortener_service: URLShortenerService = Depends(get_shortener_service),
) -> dict[UUID, dict[str, str | HttpUrl]]:
    return shortener_service.shorten_urls(urls)
