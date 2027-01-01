import asyncio
import os
import json
import logging
import firebase_admin
from firebase_admin import credentials, messaging
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.device import DeviceToken

logger = logging.getLogger(__name__)


def init_firebase() -> bool:
    """
    Initializes the Firebase Admin SDK using serviceAccountKey.json
    or the FIREBASE_CREDENTIALS_JSON environment variable.
    """
    if firebase_admin._apps:
        return True

    cred_path = os.getenv("FIREBASE_CREDENTIALS_PATH", "serviceAccountKey.json")
    cred_json = os.getenv("FIREBASE_CREDENTIALS_JSON")

    try:
        if cred_json:
            cred_dict = json.loads(cred_json)
            cred = credentials.Certificate(cred_dict)
            firebase_admin.initialize_app(cred)
            logger.info("Firebase Admin SDK initialized via FIREBASE_CREDENTIALS_JSON env var.")
            return True
        elif os.path.exists(cred_path):
            cred = credentials.Certificate(cred_path)
            firebase_admin.initialize_app(cred)
            logger.info(f"Firebase Admin SDK initialized via file: {cred_path}")
            return True
        else:
            logger.warning(
                f"Firebase service account not found at '{cred_path}'. "
                "Push notifications to closed apps will be disabled until configured."
            )
            return False
    except Exception as e:
        logger.error(f"Failed to initialize Firebase Admin SDK: {e}")
        return False


async def register_device_token(db: AsyncSession, token: str, platform: str) -> None:
    """Adds or updates an FCM device token."""
    await db.merge(DeviceToken(token=token, platform=platform))
    try:
        await db.commit()
    except IntegrityError:
        # The same token was registered by a simultaneous request.
        await db.rollback()


async def count_device_tokens(db: AsyncSession) -> int:
    return (await db.execute(select(func.count(DeviceToken.token)))).scalar_one()


async def send_email_opened_push(
    recipient_email: str,
    subject: str,
    email_id: str,
    open_count: int,
    db: AsyncSession,
) -> int:
    """
    Sends an FCM push notification to all registered device tokens.
    Wakes up the mobile device and displays an alert in the system notification tray,
    even if the Flutter app is completely killed or the screen is locked.
    """
    if not init_firebase():
        logger.warning("FCM Push skipped: Firebase Admin is not initialized.")
        return 0

    tokens = (await db.execute(select(DeviceToken.token))).scalars().all()
    if not tokens:
        logger.info("FCM Push skipped: No registered device tokens.")
        return 0

    title = "🔔 Email Opened!"
    body = f"{recipient_email} opened '{subject}' (Open #{open_count})"

    success_count = 0
    dead_tokens = []

    for token in tokens:
        try:
            message = messaging.Message(
                notification=messaging.Notification(
                    title=title,
                    body=body,
                ),
                data={
                    "email_id": str(email_id),
                    "click_action": "FLUTTER_NOTIFICATION_CLICK",
                },
                token=token,
                android=messaging.AndroidConfig(
                    priority="high",
                    notification=messaging.AndroidNotification(
                        channel_id="email_alerts_channel",
                        icon="@mipmap/ic_launcher",
                        color="#26C6DA",
                        sound="default",
                    ),
                ),
            )
            # send() blocks, so keep it off the event loop
            response = await asyncio.to_thread(messaging.send, message)
            logger.info(f"FCM push delivered to device: {response}")
            success_count += 1
        except messaging.UnregisteredError:
            logger.info(f"Stale FCM token detected ({token[:15]}...), marking for cleanup.")
            dead_tokens.append(token)
        except Exception as e:
            logger.error(f"Failed to deliver FCM push to device {token[:15]}...: {e}")

    # Remove expired or invalidated device tokens
    if dead_tokens:
        await db.execute(delete(DeviceToken).where(DeviceToken.token.in_(dead_tokens)))
        await db.commit()

    return success_count
