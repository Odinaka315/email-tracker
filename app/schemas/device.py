from pydantic import BaseModel, Field


class DeviceRegistrationRequest(BaseModel):
    device_token: str = Field(..., min_length=1, max_length=512, description="FCM device push registration token")
    platform: str = Field(default="android", max_length=20, description="Client platform (android, ios)")


class DeviceRegistrationResponse(BaseModel):
    success: bool
    message: str
    active_devices_count: int
