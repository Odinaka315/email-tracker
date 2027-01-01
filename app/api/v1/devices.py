from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.schemas.device import DeviceRegistrationRequest, DeviceRegistrationResponse
from app.services.fcm_service import count_device_tokens, register_device_token

router = APIRouter(prefix="/devices", tags=["Devices & Push Notifications"])


@router.post("/register", response_model=DeviceRegistrationResponse)
async def register_device(
    payload: DeviceRegistrationRequest, db: AsyncSession = Depends(get_db)
):
    """
    Registers a mobile device FCM push token.
    Enables background push notifications when tracked emails are opened.
    """
    await register_device_token(db, payload.device_token, payload.platform)
    return DeviceRegistrationResponse(
        success=True,
        message="Device token registered successfully for push notifications.",
        active_devices_count=await count_device_tokens(db),
    )
