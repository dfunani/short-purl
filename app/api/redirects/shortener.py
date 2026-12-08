from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException, Path
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.shortener import URLShortenerService

router = APIRouter(tags=["shortener"])


def get_shortener_service(db: Session = Depends(get_db)) -> URLShortenerService:
    return URLShortenerService(db)


@router.get("/{short_code}")
def redirect_to_url(
    short_code: str = Path(
        ...,
        description="The short code to redirect to",
        regex=rf"^[a-zA-Z0-9]{{8}}$",
    ),
    shortener_service: URLShortenerService = Depends(get_shortener_service),
) -> RedirectResponse:
    redirect_url = shortener_service.get_redirect_url(short_code)

    if redirect_url is None:
        raise HTTPException(status_code=404, detail="Short URL not found")

    return RedirectResponse(
        url=str(redirect_url.redirect_url),
        status_code=302,
        headers={
            "Location": str(redirect_url.redirect_url),
            "Cache-Control": "no-cache",
            "X-Page-ID": str(redirect_url.page_id),
        },
    )
