"""LINE 文字指令解析與 handler 行為測試(mock reply API,用 fixtures 事件 JSON)。"""

import json
from pathlib import Path

import pytest

from notifier import db
from notifier.channels.line_webhook.handlers import LineEventHandler, LruSet, parse_command

FIXTURES = json.loads(
    (Path(__file__).parent / "fixtures" / "line_events.json").read_text(encoding="utf-8")
)


# ---- parse_command ----


def test_parse_subscribe():
    assert parse_command("訂閱 https://tixcraft.com/activity/detail/x") == (
        "subscribe",
        "https://tixcraft.com/activity/detail/x",
    )


def test_parse_list():
    assert parse_command("清單") == ("list", "")
    assert parse_command("  清單  ") == ("list", "")


def test_parse_unsubscribe():
    assert parse_command("取消 2") == ("unsubscribe", "2")


def test_parse_unknown():
    assert parse_command("哈囉你好") is None
    assert parse_command("") is None
    assert parse_command("訂閱") is None  # 缺參數
    assert parse_command("清單 1") is None  # 多餘參數


# ---- LruSet ----


def test_lru_set_dedup_and_eviction():
    lru = LruSet(capacity=2)
    assert not lru.seen("a")
    assert lru.seen("a")
    assert not lru.seen("b")
    assert not lru.seen("c")  # 淘汰 a
    assert not lru.seen("a")


# ---- handler ----


class FakeReply:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    async def __call__(self, reply_token: str, text: str) -> None:
        self.calls.append((reply_token, text))


@pytest.fixture
async def setup(tmp_path):
    conn = await db.connect(str(tmp_path / "test.db"))
    reply = FakeReply()
    handler = LineEventHandler(conn, reply)
    yield conn, reply, handler
    await conn.close()


async def test_follow_creates_user_and_welcomes(setup):
    conn, reply, handler = setup
    await handler.handle(FIXTURES["follow"])
    async with conn.execute("SELECT channel, is_active FROM users") as cur:
        row = await cur.fetchone()
    assert row["channel"] == "line" and row["is_active"] == 1
    assert reply.calls[0][0] == "reply-token-follow"
    assert "歡迎" in reply.calls[0][1]


async def test_subscribe_message(setup):
    conn, reply, handler = setup
    await handler.handle(FIXTURES["message_subscribe"])
    assert "訂閱成功" in reply.calls[0][1]
    async with conn.execute("SELECT COUNT(*) AS n FROM subscriptions") as cur:
        assert (await cur.fetchone())["n"] == 1


async def test_subscribe_invalid_url_message(setup):
    _, reply, handler = setup
    await handler.handle(FIXTURES["message_subscribe_invalid"])
    assert "不是有效的 tixCraft" in reply.calls[0][1]


async def test_list_and_cancel_flow(setup):
    _, reply, handler = setup
    await handler.handle(FIXTURES["message_subscribe"])
    await handler.handle(FIXTURES["message_list"])
    assert "1." in reply.calls[-1][1]
    await handler.handle(FIXTURES["message_cancel"])
    assert "已取消訂閱" in reply.calls[-1][1]
    # 再查一次清單需用新的 webhookEventId,否則會被去重
    second_list = {**FIXTURES["message_list"], "webhookEventId": "evt-msg-003b"}
    await handler.handle(second_list)
    assert "沒有任何訂閱" in reply.calls[-1][1]


async def test_cancel_not_found(setup):
    _, reply, handler = setup
    await handler.handle(FIXTURES["message_cancel"])
    assert "查無" in reply.calls[0][1]


async def test_unknown_message_replies_usage(setup):
    _, reply, handler = setup
    await handler.handle(FIXTURES["message_unknown"])
    assert "訂閱 <tixCraft 網址>" in reply.calls[0][1]


async def test_unfollow_deactivates_user(setup):
    conn, reply, handler = setup
    await handler.handle(FIXTURES["follow"])
    await handler.handle(FIXTURES["unfollow"])
    async with conn.execute("SELECT is_active FROM users") as cur:
        assert (await cur.fetchone())["is_active"] == 0
    assert len(reply.calls) == 1  # unfollow 不回覆


async def test_redelivery_is_deduplicated(setup):
    conn, reply, handler = setup
    await handler.handle(FIXTURES["message_subscribe"])
    await handler.handle(FIXTURES["message_redelivery"])  # 相同 webhookEventId
    async with conn.execute("SELECT COUNT(*) AS n FROM subscriptions") as cur:
        assert (await cur.fetchone())["n"] == 1
    assert len(reply.calls) == 1
