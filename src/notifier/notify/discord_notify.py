"""Discord DM 推播:HTTP-only(login 後 fetch_user + send),不需 Gateway 連線。"""

import logging
from datetime import UTC, datetime

import discord

from notifier.models import Event, User
from notifier.notify.base import Notifier, format_notification

logger = logging.getLogger(__name__)


class DiscordNotifier(Notifier):
    """以 bot token 對使用者發 DM;使用者關 DM 導致失敗時回傳 False,不重試。"""

    def __init__(self, bot_token: str):
        self._token = bot_token
        self._client: discord.Client | None = None

    async def _ensure_client(self) -> discord.Client:
        if self._client is None or self._client.is_closed():
            client = discord.Client(intents=discord.Intents.none())
            await client.login(self._token)
            self._client = client
        return self._client

    async def send(self, user: User, event: Event, changed_sections: list[str]) -> bool:
        text = format_notification(event, changed_sections, datetime.now(UTC).astimezone())
        try:
            client = await self._ensure_client()
            discord_user = await client.fetch_user(int(user.channel_user_id))
            await discord_user.send(text)
            return True
        except discord.HTTPException as exc:
            logger.warning("Discord DM 發送失敗 user=%s:%s", user.id, exc)
            return False
        except Exception:
            logger.exception("Discord DM 發送異常 user=%s", user.id)
            return False

    async def close(self) -> None:
        """關閉底層 HTTP session。"""
        if self._client is not None and not self._client.is_closed():
            await self._client.close()
