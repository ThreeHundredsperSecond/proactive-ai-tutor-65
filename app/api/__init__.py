from fastapi import APIRouter

from app.api import auth, system

router = APIRouter()
router.include_router(system.router)
router.include_router(auth.router)
