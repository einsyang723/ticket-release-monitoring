"""core/subscriptions 單元測試(用暫存 SQLite)。"""

import pytest

from notifier import db
from notifier.core import subscriptions as subs

URL1 = "https://tixcraft.com/activity/detail/27_westlife"
URL2 = "https://tixcraft.com/activity/detail/27_maroon5"


@pytest.fixture
async def conn(tmp_path):
    conn = await db.connect(str(tmp_path / "test.db"))
    yield conn
    await conn.close()


async def test_get_or_create_user_creates_once(conn):
    uid1 = await subs.get_or_create_user(conn, "discord", "u123", "小明")
    uid2 = await subs.get_or_create_user(conn, "discord", "u123")
    assert uid1 == uid2


async def test_get_or_create_user_distinct_channels(conn):
    uid1 = await subs.get_or_create_user(conn, "discord", "same-id")
    uid2 = await subs.get_or_create_user(conn, "line", "same-id")
    assert uid1 != uid2


async def test_get_or_create_user_reactivates(conn):
    uid = await subs.get_or_create_user(conn, "line", "u1")
    await subs.deactivate_user(conn, "line", "u1")
    uid2 = await subs.get_or_create_user(conn, "line", "u1")
    assert uid == uid2
    async with conn.execute("SELECT is_active FROM users WHERE id = ?", (uid,)) as cur:
        assert (await cur.fetchone())["is_active"] == 1


async def test_subscribe_and_list(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    info = await subs.subscribe(conn, uid, URL1)
    assert info.index == 1 and info.url == URL1
    listed = await subs.list_subscriptions(conn, uid)
    assert [s.url for s in listed] == [URL1]


async def test_subscribe_invalid_url(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    with pytest.raises(subs.InvalidUrl):
        await subs.subscribe(conn, uid, "https://kktix.com/events/foo")


async def test_subscribe_duplicate(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    await subs.subscribe(conn, uid, URL1)
    with pytest.raises(subs.AlreadySubscribed):
        await subs.subscribe(conn, uid, URL1)


async def test_subscribe_shares_event_row(conn):
    """兩位使用者訂閱同一網址時,只建立一個 event。"""
    uid1 = await subs.get_or_create_user(conn, "discord", "u1")
    uid2 = await subs.get_or_create_user(conn, "line", "u2")
    await subs.subscribe(conn, uid1, URL1)
    await subs.subscribe(conn, uid2, URL1)
    async with conn.execute("SELECT COUNT(*) AS n FROM events") as cur:
        assert (await cur.fetchone())["n"] == 1


async def test_unsubscribe_by_index(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    await subs.subscribe(conn, uid, URL1)
    await subs.subscribe(conn, uid, URL2)
    removed = await subs.unsubscribe(conn, uid, "1")
    assert removed.url == URL1
    listed = await subs.list_subscriptions(conn, uid)
    assert [s.url for s in listed] == [URL2]


async def test_unsubscribe_by_url(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    await subs.subscribe(conn, uid, URL1)
    removed = await subs.unsubscribe(conn, uid, URL1)
    assert removed.url == URL1


async def test_unsubscribe_not_found(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    with pytest.raises(subs.NotFound):
        await subs.unsubscribe(conn, uid, "1")


async def test_last_unsubscriber_deactivates_event(conn):
    uid1 = await subs.get_or_create_user(conn, "discord", "u1")
    uid2 = await subs.get_or_create_user(conn, "line", "u2")
    await subs.subscribe(conn, uid1, URL1)
    await subs.subscribe(conn, uid2, URL1)
    await subs.unsubscribe(conn, uid1, URL1)
    async with conn.execute("SELECT is_active FROM events WHERE url = ?", (URL1,)) as cur:
        assert (await cur.fetchone())["is_active"] == 1  # 還有訂閱者
    await subs.unsubscribe(conn, uid2, URL1)
    async with conn.execute("SELECT is_active FROM events WHERE url = ?", (URL1,)) as cur:
        assert (await cur.fetchone())["is_active"] == 0  # 最後一位退訂


async def test_resubscribe_reactivates_event_and_clears_state(conn):
    uid = await subs.get_or_create_user(conn, "discord", "u1")
    await subs.subscribe(conn, uid, URL1)
    await conn.execute("UPDATE events SET last_state = '{}' WHERE url = ?", (URL1,))
    await conn.commit()
    await subs.unsubscribe(conn, uid, URL1)
    await subs.subscribe(conn, uid, URL1)
    async with conn.execute(
        "SELECT is_active, last_state FROM events WHERE url = ?", (URL1,)
    ) as cur:
        row = await cur.fetchone()
    assert row["is_active"] == 1
    assert row["last_state"] is None


async def test_core_does_not_import_channel_sdks():
    """此模組不得 import 任何 discord/line 套件。"""
    import sys

    for mod in list(sys.modules):
        if mod.startswith(("discord", "linebot")):
            del sys.modules[mod]
    import importlib

    import notifier.core.subscriptions as m

    importlib.reload(m)
    assert not any(mod.startswith(("discord", "linebot")) for mod in sys.modules)
