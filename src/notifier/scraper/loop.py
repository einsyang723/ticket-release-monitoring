"""監控主迴圈:輪詢 active events → diff → 冷卻過濾 → 分派推播。

行為準則:
- 每輪間隔 POLL_INTERVAL_SECONDS 加上 ±20% 隨機抖動。
- 單一 event 失敗採指數退避;連續失敗超過門檻(預設 10 次)標記異常並停用。
"""

import asyncio
import json
import logging
import random
import time
from datetime import UTC, datetime

import aiosqlite

from notifier import db
from notifier.config import get_settings
from notifier.models import Event
from notifier.notify.discord_notify import DiscordNotifier
from notifier.notify.dispatcher import Dispatcher
from notifier.notify.line_notify import LineNotifier
from notifier.scraper.diff import CooldownTracker, diff_states
from notifier.scraper.tixcraft import TixcraftScraper

logger = logging.getLogger(__name__)

MAX_CONSECUTIVE_FAILURES = 10


class EventBackoff:
    """單一 event 的指數退避狀態。"""

    def __init__(self, base_seconds: float):
        self._base = base_seconds
        self.failures = 0
        self._next_allowed = 0.0

    def ready(self, now: float) -> bool:
        return now >= self._next_allowed

    def record_failure(self, now: float) -> None:
        self.failures += 1
        delay = min(self._base * (2 ** (self.failures - 1)), 3600.0)
        self._next_allowed = now + delay

    def record_success(self) -> None:
        self.failures = 0
        self._next_allowed = 0.0


async def poll_event(
    conn: aiosqlite.Connection,
    scraper: TixcraftScraper,
    dispatcher: Dispatcher,
    cooldown: CooldownTracker,
    row: aiosqlite.Row,
) -> None:
    """輪詢單一 event:抓取、diff、冷卻過濾、推播、更新快照。"""
    html = await scraper.fetch(row["url"])
    new_state = scraper.parse(html)
    old_state = json.loads(row["last_state"]) if row["last_state"] else None

    if not new_state and old_state:
        # 解析不到任何票區(尚未開賣、頁面改版或暫時錯誤):
        # 保留舊快照,避免下一輪把「售完→可購買」誤判成「新票區」而漏報
        logger.warning("event=%s 解析不到票區,保留舊快照不更新", row["id"])
        await conn.execute(
            "UPDATE events SET last_checked_at = ? WHERE id = ?",
            (datetime.now(UTC).isoformat(), row["id"]),
        )
        await conn.commit()
        return

    title = row["title"]
    if not title:
        title = scraper.parse_title(html)
        if title:
            await conn.execute("UPDATE events SET title = ? WHERE id = ?", (title, row["id"]))

    changed = diff_states(old_state, new_state)
    changed = cooldown.filter(row["id"], changed, now=time.monotonic())
    if changed:
        logger.info("清票事件 event=%s(%s)票區=%s", row["id"], title or row["url"], changed)
        event = Event(
            id=row["id"],
            platform=row["platform"],
            url=row["url"],
            title=title,
            last_state=old_state,
            is_active=True,
        )
        await dispatcher.dispatch(conn, event, changed)

    await conn.execute(
        "UPDATE events SET last_state = ?, last_checked_at = ? WHERE id = ?",
        (
            json.dumps({k: v.value for k, v in new_state.items()}, ensure_ascii=False),
            datetime.now(UTC).isoformat(),
            row["id"],
        ),
    )
    await conn.commit()


async def run_loop() -> None:
    """監控迴圈進入點,直到程序被中止。"""
    settings = get_settings()
    conn = await db.connect(settings.database_path)
    scraper = TixcraftScraper(cookies_file=settings.tixcraft_cookies_file)
    dispatcher = Dispatcher(
        {
            "discord": DiscordNotifier(settings.discord_bot_token),
            "line": LineNotifier(settings.line_channel_access_token),
        }
    )
    cooldown = CooldownTracker(settings.notify_cooldown_seconds)
    backoffs: dict[int, EventBackoff] = {}

    logger.info("監控迴圈啟動,輪詢間隔 %s 秒(±20%% 抖動)", settings.poll_interval_seconds)
    try:
        while True:
            async with conn.execute(
                "SELECT id, platform, url, title, last_state FROM events WHERE is_active = 1"
            ) as cur:
                rows = await cur.fetchall()

            now = time.monotonic()
            for row in rows:
                backoff = backoffs.setdefault(
                    row["id"], EventBackoff(settings.poll_interval_seconds)
                )
                if not backoff.ready(now):
                    continue
                try:
                    await poll_event(conn, scraper, dispatcher, cooldown, row)
                    backoff.record_success()
                except Exception as exc:
                    backoff.record_failure(time.monotonic())
                    logger.warning(
                        "輪詢失敗 event=%s(連續 %s 次):%s", row["id"], backoff.failures, exc
                    )
                    if backoff.failures >= MAX_CONSECUTIVE_FAILURES:
                        # 通知管理員:MVP 以 CRITICAL log 呈現,停用避免無限重試
                        logger.critical(
                            "event=%s url=%s 連續失敗達 %s 次,已標記停用,請管理員檢查",
                            row["id"],
                            row["url"],
                            MAX_CONSECUTIVE_FAILURES,
                        )
                        await conn.execute(
                            "UPDATE events SET is_active = 0 WHERE id = ?", (row["id"],)
                        )
                        await conn.commit()

            jitter = random.uniform(0.8, 1.2)
            await asyncio.sleep(settings.poll_interval_seconds * jitter)
    finally:
        await conn.close()
