import logging
import httpx
from typing import Optional, Dict, Any

logger = logging.getLogger(__name__)

EXPO_PUSH_API_URL = "https://exp.host/--/api/v2/push/send"

def send_expo_push_notification(
    push_token: str,
    title: str,
    body: str,
    data: Optional[Dict[str, Any]] = None,
    channel_id: str = "partner-alerts"
) -> bool:
    """
    Sends a high-priority push notification to an Expo Push Token via Expo Push API.
    Delivers immediately to the device OS (Android/iOS) even if the app is closed.
    """
    if not push_token or not push_token.strip():
        logger.warning("send_expo_push_notification called with empty push_token")
        return False

    token = push_token.strip()
    # Basic check for Expo push token format
    if not (token.startswith("ExponentPushToken[") or token.startswith("ExpoPushToken[")):
        logger.warning(f"Unrecognized push token format: {token}")

    message = {
        "to": token,
        "sound": "default",
        "title": title,
        "body": body,
        "priority": "high",
        "channelId": channel_id,
        "_displayInForeground": True,
    }

    if data:
        message["data"] = data

    try:
        with httpx.Client(timeout=10.0) as client:
            response = client.post(
                EXPO_PUSH_API_URL,
                json=message,
                headers={
                    "Accept": "application/json",
                    "Accept-Encoding": "gzip, deflate",
                    "Content-Type": "application/json",
                },
            )
            if response.status_code == 200:
                result = response.json()
                logger.info(f"Expo push notification sent successfully: {result}")
                return True
            else:
                logger.error(
                    f"Expo push notification failed with status {response.status_code}: {response.text}"
                )
                return False
    except Exception as e:
        logger.error(f"Exception while sending Expo push notification: {e}")
        return False
