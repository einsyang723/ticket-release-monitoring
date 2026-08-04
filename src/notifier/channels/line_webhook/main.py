"""LINE webhook FastAPI 伺服器進入點。

驗簽章 → 立即回 200 → 事件交背景任務處理,不阻塞回應。
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator

import aiosqlite
from fastapi import FastAPI, Request, Response
from linebot.v3.messaging import (
    ApiClient,
    Configuration,
    MessagingApi,
    ReplyMessageRequest,
    TextMessage,
)

from notifier import db
from notifier.channels.line_webhook.handlers import LineEventHandler
from notifier.channels.line_webhook.signature import verify_signature
from notifier.config import get_settings

logger = logging.getLogger(__name__)


def _make_reply_fn(access_token: str):
    """建立以 line-bot-sdk 呼叫 reply API 的 async callable。"""
    configuration = Configuration(access_token=access_token)

    async def reply(reply_token: str, text: str) -> None:
        def _call() -> None:
            with ApiClient(configuration) as api_client:
                MessagingApi(api_client).reply_message(
                    ReplyMessageRequest(
                        reply_token=reply_token, messages=[TextMessage(text=text)]
                    )
                )

        # line-bot-sdk 的同步 client 丟到 thread,避免阻塞 event loop
        await asyncio.to_thread(_call)

    return reply


def create_app(
    conn: aiosqlite.Connection | None = None,
    handler: LineEventHandler | None = None,
) -> FastAPI:
    """建立 FastAPI app;測試時可注入資料庫連線與 handler。"""
    settings = get_settings()
    app = FastAPI(title="concert-notifier LINE webhook")
    app.state.conn = conn
    app.state.handler = handler
    app.state.background_tasks = set()

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if app.state.conn is None:
            app.state.conn = await db.connect(settings.database_path)
        if app.state.handler is None:
            app.state.handler = LineEventHandler(
                app.state.conn, _make_reply_fn(settings.line_channel_access_token)
            )
        yield
        await app.state.conn.close()

    app.router.lifespan_context = lifespan

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhook/line")
    async def webhook(request: Request) -> Response:
        body = await request.body()
        signature = request.headers.get("X-Line-Signature", "")
        if not verify_signature(settings.line_channel_secret, body, signature):
            logger.warning("LINE webhook 簽章驗證失敗")
            return Response(status_code=400)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            logger.warning("LINE webhook body 非合法 JSON")
            return Response(status_code=400)

        # 立即回 200,事件交背景處理
        for event in payload.get("events", []):
            task = asyncio.create_task(_safe_handle(app.state.handler, event))
            app.state.background_tasks.add(task)
            task.add_done_callback(app.state.background_tasks.discard)
        return Response(status_code=200)

    return app


async def _safe_handle(handler: LineEventHandler, event: dict) -> None:
    try:
        await handler.handle(event)
    except Exception:
        logger.exception("處理 LINE webhook 事件失敗")


app = create_app()
