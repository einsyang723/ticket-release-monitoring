"""通知分派器:依訂閱者的 users.channel 選擇 Notifier,逐一發送並記錄結果。"""

import logging

import aiosqlite

from notifier.models import Event, User
from notifier.notify.base import Notifier

logger = logging.getLogger(__name__)


class Dispatcher:
    """對某 event 的所有 active 訂閱者推播;單一收件者失敗不中斷整批發送。"""

    def __init__(self, notifiers: dict[str, Notifier]):
        self._notifiers = notifiers

    async def dispatch(
        self, conn: aiosqlite.Connection, event: Event, changed_sections: list[str]
    ) -> None:
        """推播並將每位收件者寫入 notifications 表(status = sent / failed)。"""
        async with conn.execute(
            """
            SELECT u.id, u.channel, u.channel_user_id, u.display_name, u.is_active
            FROM subscriptions s JOIN users u ON u.id = s.user_id
            WHERE s.event_id = ? AND u.is_active = 1
            """,
            (event.id,),
        ) as cur:
            rows = await cur.fetchall()

        detail = f"票區轉為可購買:{'、'.join(changed_sections)}"
        for row in rows:
            user = User(
                id=row["id"],
                channel=row["channel"],
                channel_user_id=row["channel_user_id"],
                display_name=row["display_name"],
                is_active=bool(row["is_active"]),
            )
            notifier = self._notifiers.get(user.channel)
            if notifier is None:
                logger.warning("無對應通道的 notifier:%s", user.channel)
                continue
            try:
                ok = await notifier.send(user, event, changed_sections)
            except Exception:
                # Notifier 理應自行吞錯,此處為最後防線
                logger.exception("notifier 未預期異常 channel=%s user=%s", user.channel, user.id)
                ok = False
            status = "sent" if ok else "failed"
            logger.info(
                "推播 event=%s user=%s channel=%s status=%s",
                event.id,
                user.id,
                user.channel,
                status,
            )
            await conn.execute(
                """
                INSERT INTO notifications (event_id, user_id, channel, section, detail, status)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (event.id, user.id, user.channel, "、".join(changed_sections), detail, status),
            )
        await conn.commit()
