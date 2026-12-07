from fastapi import APIRouter

from .admin import router as admin_router
from .patient import router as patient_router

router = APIRouter()
router.include_router(patient_router)
router.include_router(admin_router)
