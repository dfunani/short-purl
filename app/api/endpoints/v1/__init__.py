from fastapi import APIRouter

from app.api.endpoints.v1.shortener import router as shortener_router

router = APIRouter(prefix="/api/v1", tags=["v1"])

router.include_router(shortener_router)
