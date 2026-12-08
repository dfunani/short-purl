from fastapi import APIRouter
from app.api.pages.shortened import router as shortened_router

router = APIRouter(prefix="/pages", tags=["pages"])

router.include_router(shortened_router)
