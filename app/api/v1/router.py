"""Aggregate router mounting all /api/v1 route groups."""
from fastapi import APIRouter

from app.api.v1 import admin, ai, auth, doctors, hospitals, patients, public

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(ai.router)
api_router.include_router(public.router)
api_router.include_router(patients.router)
api_router.include_router(hospitals.router)
api_router.include_router(doctors.router)
api_router.include_router(admin.router)
