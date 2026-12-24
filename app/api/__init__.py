from fastapi import APIRouter

from app.api import auth, forward, history, system, tasks

router = APIRouter()
router.include_router(system.router)
router.include_router(auth.router)
router.include_router(tasks.router)
router.include_router(forward.router)
router.include_router(history.router)
