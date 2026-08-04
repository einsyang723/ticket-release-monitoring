"""Discord slash commands:參數解析與繁體中文訊息文案,業務邏輯一律呼叫 core。"""

import logging

import aiosqlite
import discord
from discord import app_commands

from notifier.core import subscriptions as subs

logger = logging.getLogger(__name__)


def format_subscription_list(items: list[subs.SubscriptionInfo]) -> str:
    """將訂閱清單轉為顯示文字。"""
    if not items:
        return "你目前沒有任何訂閱。使用 /subscribe 開始追蹤售票頁。"
    lines = ["你的訂閱清單:"]
    for info in items:
        title = f"{info.title} — " if info.title else ""
        lines.append(f"{info.index}. {title}{info.url}")
    return "\n".join(lines)


def register_commands(tree: app_commands.CommandTree, conn: aiosqlite.Connection) -> None:
    """將三個 slash commands 註冊到 command tree。"""

    async def _user_id(interaction: discord.Interaction) -> int:
        return await subs.get_or_create_user(
            conn, "discord", str(interaction.user.id), interaction.user.display_name
        )

    @tree.command(name="subscribe", description="訂閱 tixCraft 售票頁,清票時通知你")
    @app_commands.describe(url="tixCraft 售票頁網址")
    async def subscribe(interaction: discord.Interaction, url: str) -> None:
        uid = await _user_id(interaction)
        try:
            info = await subs.subscribe(conn, uid, url)
        except subs.InvalidUrl:
            await interaction.response.send_message(
                "這不是有效的 tixCraft 售票頁網址,請確認格式,例如:\n"
                "https://tixcraft.com/activity/detail/xxx",
                ephemeral=True,
            )
            return
        except subs.AlreadySubscribed:
            await interaction.response.send_message("你已經訂閱過這個售票頁囉!", ephemeral=True)
            return
        await interaction.response.send_message(
            f"訂閱成功!(清單編號 {info.index})\n"
            "偵測到清票時會透過私訊通知你,請確認已開啟私訊權限。",
            ephemeral=True,
        )

    @tree.command(name="list", description="查看你目前的訂閱清單")
    async def list_(interaction: discord.Interaction) -> None:
        uid = await _user_id(interaction)
        items = await subs.list_subscriptions(conn, uid)
        await interaction.response.send_message(format_subscription_list(items), ephemeral=True)

    @tree.command(name="unsubscribe", description="取消訂閱(輸入清單編號或網址)")
    @app_commands.describe(ref="清單編號或售票頁網址")
    async def unsubscribe(interaction: discord.Interaction, ref: str) -> None:
        uid = await _user_id(interaction)
        try:
            removed = await subs.unsubscribe(conn, uid, ref)
        except subs.NotFound:
            await interaction.response.send_message(
                "查無這筆訂閱,請用 /list 確認編號或網址。", ephemeral=True
            )
            return
        await interaction.response.send_message(f"已取消訂閱:{removed.url}", ephemeral=True)
