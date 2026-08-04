"""dispatcher 與監控迴圈 poll_event 的離線測試(fake scraper / notifier)。"""

import json
from pathlib import Path

import pytest

from notifier import db
from notifier.core import subscriptions as subs
from notifier.models import Event, SectionState, User
from notifier.notify.base import Notifier
from notifier.notify.dispatcher import Dispatcher
from notifier.scraper.diff import CooldownTracker
from notifier.scraper.loop import EventBackoff, poll_event

URL = "https://tixcraft.com/activity/detail/27_westlife"
FIXTURES = Path(__file__).parent / "fixtures"


class FakeNotifier(Notifier):
    def __init__(self, ok: bool = True):
        self.ok = ok
        self.sent: list[tuple[User, Event, list[str]]] = []

    async def send(self, user: User, event: Event, changed_sections: list[str]) -> bool:
        self.sent.append((user, event, changed_sections))
        return self.ok


@pytest.fixture
async def conn(tmp_path):
    conn = await db.connect(str(tmp_path / "test.db"))
    yield conn
    await conn.close()


async def _setup_subscribers(conn):
    """建立 Discord 與 LINE 各一位訂閱者,回傳 event id。"""
    uid_d = await subs.get_or_create_user(conn, "discord", "d1")
    uid_l = await subs.get_or_create_user(conn, "line", "l1")
    await subs.subscribe(conn, uid_d, URL)
    await subs.subscribe(conn, uid_l, URL)
    async with conn.execute("SELECT id FROM events WHERE url = ?", (URL,)) as cur:
        return (await cur.fetchone())["id"]


def _event(event_id: int) -> Event:
    return Event(
        id=event_id, platform="tixcraft", url=URL, title="測試場次", last_state=None, is_active=True
    )


async def test_dispatch_records_sent(conn):
    event_id = await _setup_subscribers(conn)
    d, line = FakeNotifier(), FakeNotifier()
    await Dispatcher({"discord": d, "line": line}).dispatch(conn, _event(event_id), ["紅區"])
    assert len(d.sent) == 1 and len(line.sent) == 1
    async with conn.execute("SELECT channel, status FROM notifications ORDER BY channel") as cur:
        rows = await cur.fetchall()
    assert [(r["channel"], r["status"]) for r in rows] == [
        ("discord", "sent"),
        ("line", "sent"),
    ]


async def test_dispatch_one_channel_failure_does_not_block_other(conn):
    event_id = await _setup_subscribers(conn)
    d, line = FakeNotifier(ok=False), FakeNotifier()
    await Dispatcher({"discord": d, "line": line}).dispatch(conn, _event(event_id), ["紅區"])
    assert len(line.sent) == 1  # LINE 不受 Discord 失敗影響
    async with conn.execute(
        "SELECT status FROM notifications WHERE channel = 'discord'"
    ) as cur:
        assert (await cur.fetchone())["status"] == "failed"


async def test_dispatch_skips_inactive_users(conn):
    event_id = await _setup_subscribers(conn)
    await subs.deactivate_user(conn, "line", "l1")
    d, line = FakeNotifier(), FakeNotifier()
    await Dispatcher({"discord": d, "line": line}).dispatch(conn, _event(event_id), ["紅區"])
    assert len(line.sent) == 0 and len(d.sent) == 1


class FakeScraper:
    """回傳固定 fixture HTML 的假 scraper。"""

    def __init__(self, html: str):
        self._html = html
        self._real = __import__(
            "notifier.scraper.tixcraft", fromlist=["TixcraftScraper"]
        ).TixcraftScraper()

    async def fetch(self, url: str) -> str:
        return self._html

    def parse(self, html: str) -> dict[str, SectionState]:
        return self._real.parse(html)

    def parse_title(self, html: str) -> str | None:
        return self._real.parse_title(html)


async def test_poll_event_soldout_to_available_notifies(conn):
    """模擬售完 → 可購買:訂閱者收到推播且 last_state 更新。"""
    event_id = await _setup_subscribers(conn)
    soldout_state = {"紅2A區": "sold_out", "黃2C區": "sold_out", "綠3F區": "sold_out"}
    await conn.execute(
        "UPDATE events SET last_state = ? WHERE id = ?",
        (json.dumps(soldout_state, ensure_ascii=False), event_id),
    )
    await conn.commit()

    html = (FIXTURES / "tixcraft_area_available.html").read_text(encoding="utf-8")
    d, line = FakeNotifier(), FakeNotifier()
    dispatcher = Dispatcher({"discord": d, "line": line})
    cooldown = CooldownTracker(300)

    async with conn.execute(
        "SELECT id, platform, url, title, last_state FROM events WHERE id = ?", (event_id,)
    ) as cur:
        row = await cur.fetchone()
    await poll_event(conn, FakeScraper(html), dispatcher, cooldown, row)

    assert len(d.sent) == 1 and len(line.sent) == 1
    assert sorted(d.sent[0][2]) == ["紅2A區", "綠3F區", "黃2C區"]
    async with conn.execute(
        "SELECT last_state, title FROM events WHERE id = ?", (event_id,)
    ) as cur:
        row = await cur.fetchone()
    assert json.loads(row["last_state"])["紅2A區"] == "available"
    assert row["title"] == "週華健 2026 台北演唱會"  # 自動補標題


async def test_poll_event_first_poll_no_notify(conn):
    """首次輪詢(last_state 為 NULL)不推播。"""
    event_id = await _setup_subscribers(conn)
    html = (FIXTURES / "tixcraft_area_available.html").read_text(encoding="utf-8")
    d = FakeNotifier()
    async with conn.execute(
        "SELECT id, platform, url, title, last_state FROM events WHERE id = ?", (event_id,)
    ) as cur:
        row = await cur.fetchone()
    await poll_event(conn, FakeScraper(html), Dispatcher({"discord": d}), CooldownTracker(300), row)
    assert d.sent == []


async def test_poll_event_empty_parse_keeps_snapshot(conn):
    """解析不到票區時保留舊快照,避免後續漏報。"""
    event_id = await _setup_subscribers(conn)
    soldout_state = {"紅2A區": "sold_out"}
    await conn.execute(
        "UPDATE events SET last_state = ? WHERE id = ?",
        (json.dumps(soldout_state, ensure_ascii=False), event_id),
    )
    await conn.commit()

    d = FakeNotifier()
    async with conn.execute(
        "SELECT id, platform, url, title, last_state FROM events WHERE id = ?", (event_id,)
    ) as cur:
        row = await cur.fetchone()
    await poll_event(
        conn,
        FakeScraper("<html><body>維護中</body></html>"),
        Dispatcher({"discord": d}),
        CooldownTracker(300),
        row,
    )
    assert d.sent == []
    async with conn.execute("SELECT last_state FROM events WHERE id = ?", (event_id,)) as cur:
        assert json.loads((await cur.fetchone())["last_state"]) == soldout_state


def test_backoff_exponential_and_reset():
    b = EventBackoff(base_seconds=60)
    b.record_failure(now=0.0)
    assert not b.ready(59.0) and b.ready(60.0)
    b.record_failure(now=60.0)
    assert not b.ready(179.0) and b.ready(180.0)  # 60 + 120
    b.record_success()
    assert b.ready(0.0) and b.failures == 0
