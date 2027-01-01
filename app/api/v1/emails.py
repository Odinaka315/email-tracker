import logging
import httpx
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Form, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc, update
from sqlalchemy.orm import selectinload
from pydantic import EmailStr
from app.config import settings
from app.database import get_db
from app.utils.urls import public_base_url
from app.models.email import TrackedEmail
from app.schemas.email import (
    TrackedEmailCreate,
    TrackedEmailResponse,
    TrackedEmailDetailResponse,
)
from app.services.email_service import (
    generate_tracking_token,
    build_tracking_pixel_url,
    generate_tracking_pixel_html,
    convert_text_to_html,
    inject_tracking_pixel,
    send_email_via_brevo,
)

router = APIRouter(prefix="/emails", tags=["Emails"])
logger = logging.getLogger("email_alerts.emails")


def _format_email_response(email: TrackedEmail, base_url: str = None) -> TrackedEmailResponse:
    pixel_url = build_tracking_pixel_url(email.tracking_token, base_url)
    pixel_html = generate_tracking_pixel_html(email.tracking_token, base_url)
    return TrackedEmailResponse(
        id=email.id,
        index=email.index,
        sender_id=email.sender_id,
        tracking_token=email.tracking_token,
        recipient_email=email.recipient_email,
        subject=email.subject,
        status=email.status,
        open_count=email.open_count,
        click_count=email.click_count,
        first_opened_at=email.first_opened_at,
        last_opened_at=email.last_opened_at,
        meta_data=email.meta_data,
        created_at=email.created_at,
        updated_at=email.updated_at,
        tracking_pixel_url=pixel_url,
        tracking_pixel_html=pixel_html,
    )


async def _mark_sent(db: AsyncSession, email_id: str) -> None:
    # Only from SENDING, so an open recorded meanwhile stays OPENED.
    await db.execute(
        update(TrackedEmail)
        .where(TrackedEmail.id == email_id, TrackedEmail.status == "SENDING")
        .values(status="SENT")
        .execution_options(synchronize_session=False)
    )
    await db.commit()


async def _discard(db: AsyncSession, email: TrackedEmail) -> None:
    await db.delete(email)
    await db.commit()


@router.post("/track", response_model=TrackedEmailResponse, status_code=201)
async def create_tracked_email(
    payload: TrackedEmailCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Registers a new email for open tracking.
    Generates tracking token, tracking pixel URL, and converts plain text body or injects the pixel tag into provided HTML.
    """
    token = generate_tracking_token()
    base_url = public_base_url(request)

    tracked_email = TrackedEmail(
        sender_id=payload.sender_id or "default_sender",
        tracking_token=token,
        recipient_email=payload.recipient_email,
        subject=payload.subject,
        status="SENT",
        meta_data=payload.meta_data or {},
    )

    db.add(tracked_email)
    await db.commit()
    await db.refresh(tracked_email)

    injected_html = None
    if payload.body:
        html_content = convert_text_to_html(payload.body, token=token, base_url=base_url)
        injected_html = inject_tracking_pixel(html_content, token, base_url)
    elif payload.html_body:
        injected_html = inject_tracking_pixel(payload.html_body, token, base_url)

    res = _format_email_response(tracked_email, base_url)
    res.injected_html = injected_html
    return res


@router.post("/send", response_model=TrackedEmailResponse, status_code=201)
async def send_tracked_email(
    request: Request,
    recipient_email: EmailStr = Form(..., description="Recipient email address"),
    subject: str = Form(..., max_length=500, description="Email subject line"),
    body: Optional[str] = Form(default=None, description="Normal plain text email body (no HTML syntax needed)"),
    html_body: Optional[str] = Form(default=None, description="Optional raw HTML email body"),
    sender_name: str = Form(default="Email Alerts", max_length=100),
    sender_email: Optional[EmailStr] = Form(default=None),
    sender_id: str = Form(default="default_sender", max_length=100),
    attachments: List[UploadFile] = File(default=[]),
    db: AsyncSession = Depends(get_db),
):
    """
    Sends an email with tracking pixel injected, and optional attachments.
    Accepts normal plain text in 'body' (automatically formatted into tracked email HTML)
    or raw HTML in 'html_body'.

    The record is saved as 'SENDING' before calling Brevo, so a pixel fetched
    immediately on delivery is not lost. It becomes 'SENT' on success and is
    removed if Brevo rejects the message.
    """
    if not body and not html_body:
        raise HTTPException(
            status_code=422,
            detail="Email body is required. Please provide 'body' as normal text.",
        )

    token = generate_tracking_token()
    base_url = public_base_url(request)

    # Prepare HTML content and plain text fallback
    if body:
        plain_text = body
        html_content = convert_text_to_html(body, token=token, base_url=base_url)
    else:
        plain_text = None
        html_content = html_body

    # Inject tracking pixel into HTML
    injected_html = inject_tracking_pixel(html_content, token, base_url)

    if not (sender_email or settings.SENDER_EMAIL):
        raise HTTPException(status_code=500, detail="SENDER_EMAIL is not configured.")

    total_size = sum(f.size or 0 for f in attachments)
    if total_size > settings.MAX_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Attachments are too large.")

    tracked_email = TrackedEmail(
        sender_id=sender_id,
        tracking_token=token,
        recipient_email=recipient_email,
        subject=subject,
        status="SENDING",
        meta_data={},
    )
    db.add(tracked_email)
    await db.commit()

    try:
        await send_email_via_brevo(
            recipient_email=recipient_email,
            subject=subject,
            html_content=injected_html,
            text_content=plain_text,
            sender_name=sender_name,
            sender_email=sender_email,
            attachments=attachments if attachments else None,
        )
    except httpx.ConnectTimeout:
        await _discard(db, tracked_email)
        raise HTTPException(status_code=502, detail="Could not reach the email service.")
    except httpx.TimeoutException:
        # Brevo may have accepted the message, so keep the record.
        await _mark_sent(db, tracked_email.id)
        raise HTTPException(
            status_code=504,
            detail="The email service timed out. Your email may have been sent; check before resending.",
        )
    except HTTPException:
        await _discard(db, tracked_email)
        raise
    except Exception as e:
        logger.error(f"Unexpected error while sending email: {e}", exc_info=True)
        await _discard(db, tracked_email)
        raise HTTPException(
            status_code=500,
            detail="Email was not sent successfully. Please try again later.",
        )

    await _mark_sent(db, tracked_email.id)
    await db.refresh(tracked_email)

    res = _format_email_response(tracked_email, base_url)
    res.injected_html = injected_html
    return res


@router.get("", response_model=List[TrackedEmailResponse])
async def list_tracked_emails(
    request: Request,
    sender_id: Optional[str] = Query(None, description="Filter by sender ID"),
    status: Optional[str] = Query(None, description="Filter by status (SENDING, SENT, OPENED)"),
    recipient: Optional[str] = Query(None, description="Filter by recipient email"),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
):
    """
    Lists tracked emails with pagination and optional filters.
    """
    base_url = public_base_url(request)
    stmt = select(TrackedEmail).order_by(desc(TrackedEmail.created_at)).offset(skip).limit(limit)

    if sender_id:
        stmt = stmt.where(TrackedEmail.sender_id == sender_id)
    if status:
        stmt = stmt.where(TrackedEmail.status == status)
    if recipient:
        stmt = stmt.where(TrackedEmail.recipient_email.icontains(recipient, autoescape=True))

    result = await db.execute(stmt)
    emails = result.scalars().all()

    return [_format_email_response(e, base_url) for e in emails]


@router.get("/{email_id}", response_model=TrackedEmailDetailResponse)
async def get_tracked_email_detail(
    email_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Retrieves full details of a tracked email, including all recorded open events.
    """
    base_url = public_base_url(request)
    stmt = (
        select(TrackedEmail)
        .where(TrackedEmail.id == email_id)
        .options(selectinload(TrackedEmail.open_events))
    )
    result = await db.execute(stmt)
    email = result.scalars().first()

    if not email:
        raise HTTPException(status_code=404, detail="Tracked email not found")

    res = _format_email_response(email, base_url)
    detail_res = TrackedEmailDetailResponse(**res.model_dump())
    detail_res.open_events = [e for e in email.open_events]
    return detail_res


@router.delete("/{email_id}", status_code=204)
async def delete_tracked_email(
    email_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Deletes a tracked email and its associated open/click events.
    """
    stmt = select(TrackedEmail).where(TrackedEmail.id == email_id)
    result = await db.execute(stmt)
    email = result.scalars().first()

    if not email:
        raise HTTPException(status_code=404, detail="Tracked email not found")

    await db.delete(email)
    await db.commit()
    return None
