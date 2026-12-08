from pathlib import Path
from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["shortened"])

_TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "templates" / "index.html"


def _render_page(short_code: UUID) -> HTMLResponse:
    html = _TEMPLATE_PATH.read_text(encoding="utf-8")
    return HTMLResponse(content=html.replace("{{ short_code }}", str(short_code)))


@router.get("/{short_code}", response_class=HTMLResponse)
def get_shortened_page(
    short_code: UUID,
) -> HTMLResponse:
    return _render_page(short_code)
