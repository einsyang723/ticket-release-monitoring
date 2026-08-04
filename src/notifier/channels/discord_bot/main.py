"""Discord bot 進入點:Gateway 連線、slash command 註冊、資料庫連線。"""

import logging

import discord
from discord import app_commands

from notifier import db
from notifier.channels.discord_bot.commands import register_commands
from notifier.config import get_settings

logger = logging.getLogger(__name__)


class NotifierClient(discord.Client):
    """啟動時連線資料庫並同步 slash commands 的 Discord client。"""

    def __init__(self, database_path: str):
        intents = discord.Intents.default()
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self._database_path = database_path

    async def setup_hook(self) -> None:
        self.db = await db.connect(self._database_path)
        register_commands(self.tree, self.db)
        await self.tree.sync()
        logger.info("slash commands 已同步")

    async def on_ready(self) -> None:
        logger.info("Discord bot 已上線:%s", self.user)

    async def close(self) -> None:
        if hasattr(self, "db"):
            await self.db.close()
        await super().close()


def main() -> None:
    """CLI 進入點。"""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s"
    )
    settings = get_settings()
    if not settings.discord_bot_token:
        raise SystemExit("缺少 DISCORD_BOT_TOKEN,請確認 .env 設定。")
    client = NotifierClient(settings.database_path)
    client.run(settings.discord_bot_token, log_handler=None)


if __name__ == "__main__":
    main()
