import secrets
from typing import Optional

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app.config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def is_valid_api_key(provided: Optional[str]) -> bool:
    if not settings.API_KEY:
        return True
    return bool(provided) and secrets.compare_digest(
        provided.encode(), settings.API_KEY.encode()
    )


async def require_api_key(provided: Optional[str] = Security(api_key_header)) -> None:
    if not is_valid_api_key(provided):
        raise HTTPException(status_code=401, detail="Missing or invalid API key")
