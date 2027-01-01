from fastapi import APIRouter, Depends
from app.security import require_api_key
from app.api.v1.tracking import router as tracking_router
from app.api.v1.emails import router as emails_router
from app.api.v1.stats import router as stats_router
from app.api.v1.devices import router as devices_router

api_v1_router = APIRouter()
api_v1_router.include_router(tracking_router)
api_v1_router.include_router(emails_router, dependencies=[Depends(require_api_key)])
api_v1_router.include_router(stats_router, dependencies=[Depends(require_api_key)])
api_v1_router.include_router(devices_router, dependencies=[Depends(require_api_key)])

__all__ = ["api_v1_router"]
