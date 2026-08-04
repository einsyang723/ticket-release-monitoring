"""LINE webhook 事件處理:follow / unfollow / message(text)。

回覆一律透過注入的 reply callable(reply token,免費),不使用 push。
以 webhookEventId 做記憶體 LRU 去重(MVP 不需持久化)。
"""

import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable

import aiosqlite

from notifier.core import subscriptions as subs

logger = logging.getLogger(__name__)

ReplyFn = Callable[[str, str], Awaitable[None]]  # (reply_token, text) -> None

WELCOME_TEXT = (
    "歡迎使用演唱會清票通知!\n"
    "指令:\n"
    "・訂閱 <tixCraft 網址> —— 追蹤售票頁\n"
    "・清單 —— 查看目前訂閱\n"
    "・取消 <編號> —— 取消訂閱\n"
    "偵測到票區從售完變為可購買時,會立即通知你。"
)

USAGE_TEXT = (
    "看不懂這個指令,請使用:\n"
    "・訂閱 <tixCraft 網址>\n"
    "・清單\n"
    "・取消 <編號>"
)


class LruSet:
    """固定容量的 LRU 集合,用於 webhookEventId 去重。"""

    def __init__(self, capacity: int = 1000):
        self._capacity = capacity
        self._items: OrderedDict[str, None] = OrderedDict()

    def seen(self, key: str) -> bool:
        """回傳 key 是否已出現過,並記錄本次出現。"""
        if key in self._items:
            self._items.move_to_end(key)
            return True
        self._items[key] = None
        if len(self._items) > self._capacity:
            self._items.popitem(last=False)
        return False


def parse_command(text: str) -> tuple[str, str] | None:
    """解析文字指令,回傳 (指令, 參數);無法解析時回傳 None。"""
    parts = text.strip().split(maxsplit=1)
    if not parts:
        return None
    cmd, arg = parts[0], parts[1].strip() if len(parts) > 1 else ""
    if cmd == "訂閱" and arg:
        return ("subscribe", arg)
    if cmd == "清單" and not arg:
        return ("list", "")
    if cmd == "取消" and arg:
        return ("unsubscribe", arg)
    return None


def _format_list(items: list[subs.SubscriptionInfo]) -> str:
    if not items:
        return "你目前沒有任何訂閱。傳送「訂閱 <網址>」開始追蹤售票頁。"
    lines = ["你的訂閱清單:"]
    for info in items:
        title = f"{info.title} — " if info.title else ""
        lines.append(f"{info.index}. {title}{info.url}")
    return "\n".join(lines)


class LineEventHandler:
    """處理已通過簽章驗證的 LINE webhook 事件。"""

    def __init__(self, conn: aiosqlite.Connection, reply: ReplyFn):
        self._conn = conn
        self._reply = reply
        self._dedup = LruSet()

    async def handle(self, event: dict) -> None:
        """處理單一 webhook 事件;重複事件與未知類型靜默略過。"""
        event_id = event.get("webhookEventId")
        if event_id and self._dedup.seen(event_id):
            logger.info("略過重送事件 %s", event_id)
            return
        etype = event.get("type")
        if etype == "follow":
            await self._on_follow(event)
        elif etype == "unfollow":
            await self._on_unfollow(event)
        elif etype == "message" and event.get("message", {}).get("type") == "text":
            await self._on_text_message(event)

    async def _on_follow(self, event: dict) -> None:
        user_id = event["source"]["userId"]
        await subs.get_or_create_user(self._conn, "line", user_id)
        await self._reply(event["replyToken"], WELCOME_TEXT)

    async def _on_unfollow(self, event: dict) -> None:
        user_id = event["source"]["userId"]
        await subs.deactivate_user(self._conn, "line", user_id)
        logger.info("LINE 使用者 unfollow,已設為 inactive")

    async def _on_text_message(self, event: dict) -> None:
        reply_token = event["replyToken"]
        text = event["message"]["text"]
        parsed = parse_command(text)
        if parsed is None:
            await self._reply(reply_token, USAGE_TEXT)
            return
        command, arg = parsed
        uid = await subs.get_or_create_user(self._conn, "line", event["source"]["userId"])
        if command == "subscribe":
            try:
                info = await subs.subscribe(self._conn, uid, arg)
            except subs.InvalidUrl:
                await self._reply(
                    reply_token,
                    "這不是有效的 tixCraft 售票頁網址,請確認格式,例如:\n"
                    "https://tixcraft.com/activity/detail/xxx",
                )
            except subs.AlreadySubscribed:
                await self._reply(reply_token, "你已經訂閱過這個售票頁囉!")
            else:
                await self._reply(
                    reply_token, f"訂閱成功!(清單編號 {info.index})\n偵測到清票時會立即通知你。"
                )
        elif command == "list":
            items = await subs.list_subscriptions(self._conn, uid)
            await self._reply(reply_token, _format_list(items))
        elif command == "unsubscribe":
            try:
                removed = await subs.unsubscribe(self._conn, uid, arg)
            except subs.NotFound:
                await self._reply(reply_token, "查無這筆訂閱,請傳送「清單」確認編號。")
            else:
                await self._reply(reply_token, f"已取消訂閱:{removed.url}")
