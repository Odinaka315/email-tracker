import logging
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, HTTPException, Request, Response, BackgroundTasks, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from app.database import get_db, AsyncSessionLocal
from app.utils.pixel import TRANSPARENT_1X1_GIF, TRACKING_PIXEL_HEADERS
from app.services.tracking_service import record_open_event
from app.models.email import TrackedEmail
from app.models.event import ClickEvent
from app.utils.user_agent import parse_user_agent, get_client_ip

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/track", tags=["Tracking"])


async def _process_open_background(token: str, headers: dict, client_host: str):
    """Background task to record open event without delaying pixel delivery."""
    async with AsyncSessionLocal() as db:
        try:
            await record_open_event(db, token, headers, client_host)
        except Exception as e:
            logger.error(f"Error in background open event processing: {e}")


@router.get("/open/{token}.gif")
@router.get("/open/{token}")
async def track_email_open(
    token: str,
    request: Request,
    background_tasks: BackgroundTasks,
):
    """
    Tracking pixel endpoint.
    Returns a 43-byte transparent 1x1 GIF with no-cache headers immediately,
    and logs the open event asynchronously.
    """
    # Clean token (remove .gif extension if matched in fallback route)
    clean_token = token.removesuffix(".gif")
    
    headers_dict = dict(request.headers)
    client_host = request.client.host if request.client else ""

    # Process open event in background so image delivery is instant (< 5ms)
    background_tasks.add_task(
        _process_open_background,
        token=clean_token,
        headers=headers_dict,
        client_host=client_host,
    )

    return Response(
        content=TRANSPARENT_1X1_GIF,
        media_type="image/gif",
        headers=TRACKING_PIXEL_HEADERS,
    )


@router.get("/click/{token}")
async def track_link_click(
    token: str,
    request: Request,
    url: str = Query(..., description="Target destination URL"),
    db: AsyncSession = Depends(get_db),
):
    """
    Link click tracking redirect proxy.
    Logs the click and redirects to an http(s) destination, for known tokens only.
    """
    clean_token = token.removesuffix(".gif")

    try:
        target = urlsplit(url)
    except ValueError:
        target = None
    if not target or target.scheme.lower() not in ("http", "https") or not target.netloc:
        raise HTTPException(status_code=400, detail="Invalid destination URL")

    stmt = select(TrackedEmail.id).where(TrackedEmail.tracking_token == clean_token)
    email_id = (await db.execute(stmt)).scalar_one_or_none()
    if not email_id:
        raise HTTPException(status_code=404, detail="Unknown tracking link")

    # A logging failure must not stop the reader from reaching the page.
    try:
        headers_dict = dict(request.headers)
        client_host = request.client.host if request.client else ""
        user_agent = headers_dict.get("user-agent", "")

        await db.execute(
            update(TrackedEmail)
            .where(TrackedEmail.id == email_id)
            .values(click_count=TrackedEmail.click_count + 1)
        )
        db.add(
            ClickEvent(
                tracked_email_id=email_id,
                target_url=url[:2048],
                ip_address=get_client_ip(headers_dict, client_host)[:45],
                user_agent=user_agent[:1000],
                device_type=parse_user_agent(user_agent)["device_type"],
            )
        )
        await db.commit()
    except Exception as e:
        logger.error(f"Failed to record click for email {email_id}: {e}")
        await db.rollback()

    return RedirectResponse(url=url, status_code=307)
