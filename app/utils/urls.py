from fastapi import Request

from app.config import settings


def public_base_url(request: Request) -> str:
    """
    Prefer the configured address. Behind a proxy such as Render's, request.base_url
    can report http:// even though the service is reached over https://.
    """
    url = settings.BASE_URL or settings.RENDER_EXTERNAL_URL or str(request.base_url)
    return url.rstrip("/")
