"""API endpoints root router - includes all API versions."""

from fastapi import APIRouter

from app.api.endpoints.health import router as health_router
from app.api.endpoints.v1 import router as v1_router

# Root API router - all API routes will be under /url-shortener prefix
router = APIRouter(prefix="/url-shortener", tags=["api"])


# Include versioned routers
router.include_router(health_router)
router.include_router(v1_router)
