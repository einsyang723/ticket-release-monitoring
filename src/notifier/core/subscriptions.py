"""訂閱/退訂/清單的共用業務邏輯(通道無關)。

Discord 與 LINE 的指令層都呼叫這裡,不得在通道層重複實作。
本模組不 import 任何 discord/line 套件。
"""

from dataclasses import dataclass

import aiosqlite

from notifier.scraper.tixcraft import is_valid_ticket_url


class SubscriptionError(Exception):
    """訂閱相關錯誤的基底類別,由通道層轉成各自的訊息文案。"""


class InvalidUrl(SubscriptionError):
    """網址不是可接受的 tixCraft 售票頁。"""


class AlreadySubscribed(SubscriptionError):
    """使用者已訂閱此售票頁。"""


class NotFound(SubscriptionError):
    """查無對應的訂閱。"""


@dataclass(frozen=True)
class SubscriptionInfo:
    """回傳給通道層顯示用的訂閱資訊。"""

    subscription_id: int
    index: int  # 使用者清單中的序號(從 1 起算)
    url: str
    title: str | None


async def get_or_create_user(
    conn: aiosqlite.Connection,
    channel: str,
    channel_user_id: str,
    display_name: str | None = None,
) -> int:
    """取得或建立使用者,回傳 user id;既有使用者會重新啟用。"""
    async with conn.execute(
        "SELECT id, is_active FROM users WHERE channel = ? AND channel_user_id = ?",
        (channel, channel_user_id),
    ) as cur:
        row = await cur.fetchone()
    if row is not None:
        if not row["is_active"]:
            await conn.execute("UPDATE users SET is_active = 1 WHERE id = ?", (row["id"],))
            await conn.commit()
        return row["id"]
    cur = await conn.execute(
        "INSERT INTO users (channel, channel_user_id, display_name) VALUES (?, ?, ?)",
        (channel, channel_user_id, display_name),
    )
    await conn.commit()
    return cur.lastrowid


async def deactivate_user(conn: aiosqlite.Connection, channel: str, channel_user_id: str) -> None:
    """將使用者設為 inactive(例如 LINE unfollow),不存在時靜默略過。"""
    await conn.execute(
        "UPDATE users SET is_active = 0 WHERE channel = ? AND channel_user_id = ?",
        (channel, channel_user_id),
    )
    await conn.commit()


async def subscribe(conn: aiosqlite.Connection, user_id: int, url: str) -> SubscriptionInfo:
    """訂閱售票頁:驗證網址、upsert event、建立訂閱。

    Raises:
        InvalidUrl: 網址不是 tixCraft 售票頁。
        AlreadySubscribed: 已訂閱過同一頁面。
    """
    url = url.strip()
    if not is_valid_ticket_url(url):
        raise InvalidUrl(url)

    async with conn.execute("SELECT id, is_active FROM events WHERE url = ?", (url,)) as cur:
        event_row = await cur.fetchone()
    if event_row is None:
        cur = await conn.execute("INSERT INTO events (url) VALUES (?)", (url,))
        event_id = cur.lastrowid
    else:
        event_id = event_row["id"]
        if not event_row["is_active"]:
            # 重新啟用時清除舊快照,避免拿數天前的狀態誤判清票
            await conn.execute(
                "UPDATE events SET is_active = 1, last_state = NULL WHERE id = ?", (event_id,)
            )

    async with conn.execute(
        "SELECT id FROM subscriptions WHERE user_id = ? AND event_id = ?", (user_id, event_id)
    ) as cur:
        if await cur.fetchone() is not None:
            await conn.commit()
            raise AlreadySubscribed(url)

    await conn.execute(
        "INSERT INTO subscriptions (user_id, event_id) VALUES (?, ?)", (user_id, event_id)
    )
    await conn.commit()
    subs = await list_subscriptions(conn, user_id)
    for info in subs:
        if info.url == url:
            return info
    raise RuntimeError("subscription not found after insert")  # 理論上不可能


async def list_subscriptions(conn: aiosqlite.Connection, user_id: int) -> list[SubscriptionInfo]:
    """列出使用者的訂閱,依建立時間排序並附序號(從 1 起算)。"""
    async with conn.execute(
        """
        SELECT s.id AS sid, e.url AS url, e.title AS title
        FROM subscriptions s JOIN events e ON e.id = s.event_id
        WHERE s.user_id = ?
        ORDER BY s.id
        """,
        (user_id,),
    ) as cur:
        rows = await cur.fetchall()
    return [
        SubscriptionInfo(subscription_id=row["sid"], index=i, url=row["url"], title=row["title"])
        for i, row in enumerate(rows, start=1)
    ]


async def unsubscribe(conn: aiosqlite.Connection, user_id: int, ref: str) -> SubscriptionInfo:
    """退訂:`ref` 可為清單序號或售票頁網址。

    最後一位訂閱者退訂時,將 event 標記 inactive。

    Raises:
        NotFound: 查無對應的訂閱。
    """
    subs = await list_subscriptions(conn, user_id)
    ref = ref.strip()
    target: SubscriptionInfo | None = None
    if ref.isdigit():
        idx = int(ref)
        target = next((s for s in subs if s.index == idx), None)
    else:
        target = next((s for s in subs if s.url == ref), None)
    if target is None:
        raise NotFound(ref)

    async with conn.execute(
        "SELECT event_id FROM subscriptions WHERE id = ?", (target.subscription_id,)
    ) as cur:
        row = await cur.fetchone()
    event_id = row["event_id"]

    await conn.execute("DELETE FROM subscriptions WHERE id = ?", (target.subscription_id,))
    async with conn.execute(
        "SELECT COUNT(*) AS n FROM subscriptions WHERE event_id = ?", (event_id,)
    ) as cur:
        remaining = (await cur.fetchone())["n"]
    if remaining == 0:
        await conn.execute("UPDATE events SET is_active = 0 WHERE id = ?", (event_id,))
    await conn.commit()
    return target
