from sqlalchemy import Column, DateTime, String, func

from app.database import Base


class DeviceToken(Base):
    __tablename__ = "device_tokens"

    token = Column(String(512), primary_key=True)
    platform = Column(String(20), nullable=False, default="android")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
