from fastapi import APIRouter
from app.api.redirects.shortener import router as shortener_router

router = APIRouter(tags=["redirects"])

router.include_router(shortener_router)
