"""LINE push message 推播實作(計入官方帳號月推播額度)。"""

import asyncio
import logging
from datetime import UTC, datetime

from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    MessagingApi,
    PushMessageRequest,
    TextMessage,
)

from notifier.models import Event, User
from notifier.notify.base import Notifier, format_notification

logger = logging.getLogger(__name__)


class LineNotifier(Notifier):
    """以 line-bot-sdk 發送 push message;額度用盡或使用者封鎖時回傳 False。"""

    def __init__(self, channel_access_token: str):
        self._configuration = Configuration(access_token=channel_access_token)

    async def send(self, user: User, event: Event, changed_sections: list[str]) -> bool:
        text = format_notification(event, changed_sections, datetime.now(UTC).astimezone())

        def _call() -> None:
            with ApiClient(self._configuration) as api_client:
                MessagingApi(api_client).push_message(
                    PushMessageRequest(
                        to=user.channel_user_id, messages=[TextMessage(text=text)]
                    )
                )

        try:
            # line-bot-sdk 同步 client 丟到 thread,避免阻塞監控迴圈
            await asyncio.to_thread(_call)
            return True
        except Exception:
            logger.exception("LINE push 發送失敗 user=%s", user.id)
            return False
