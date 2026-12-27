"""Web service.  Run:  uvicorn app.main:app"""
import asyncio
import hmac
import logging
import os
import time
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Annotated

import psycopg
from fastapi import FastAPI, Header, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from psycopg_pool import ConnectionPool, PoolTimeout
from pydantic import AfterValidator, AwareDatetime, BaseModel, Field

from app import ai as real_ai
from app import db, messages, replies, staff
from app.orders import BRANDS, normalise_phone

log = logging.getLogger("support")

MAX_BODY = 1_000_000  # bytes


class SmallBodies:
    """Stops reading a request as soon as it is too big."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        size = 0

        async def counted():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > MAX_BODY:
                raise HTTPException(413, "too large")
            return message
        await self.app(scope, counted if scope["type"] == "http" else receive, send)


def _brand(value: str) -> str:
    if value not in BRANDS:
        raise ValueError("unknown brand")
    return value


def _phone(value: str) -> str:
    phone = normalise_phone(value)
    if not phone:
        raise ValueError("not a valid mobile number")
    return phone


def _no_nul(value: str) -> str:
    if "\x00" in value:  # Postgres can't store it
        raise ValueError("contains a NUL character")
    return value


class Event(BaseModel):
    """One line of events.jsonl."""
    event_id: Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_no_nul)]
    tenant: Annotated[str, AfterValidator(_brand)]
    sender: Annotated[str, Field(alias="from", max_length=30), AfterValidator(_phone)]
    seq: Annotated[int, Field(ge=1, le=2_000_000_000)]
    sent_at: AwareDatetime
    text: Annotated[str, Field(max_length=4000), AfterValidator(_no_nul)]


def create_app(wait_seconds: float = 3.0, sweep_seconds: float = 2.0,
               staff_users: str | None = None,
               ai: Callable[[dict], Awaitable[str | real_ai.Answer]] | None = None,
               ai_seconds: float = 2 * real_ai.SECONDS + 1,
               **connection) -> FastAPI:
    """`wait_seconds` is how long a message waits for a missing earlier one.

    `ai` gets the prompt and returns its raw JSON answer: a reply and an action. If it is
    slow, fails or makes no sense, only an order's status is still answered, and the rest
    goes to a person.
    """
    people = staff.read_users(staff_users or os.environ.get("STAFF_USERS", ""))
    pool = ConnectionPool(os.environ.get("DATABASE_URL", db.LOCAL_URL), open=False,
                          min_size=1, max_size=10, timeout=5,
                          kwargs={"autocommit": True, "connect_timeout": 5, **connection})

    def on_database(work, *args, **kwargs):
        with pool.connection() as conn:
            return work(conn, *args, **kwargs)

    async def handle(message_id):
        result = await run_in_threadpool(
            on_database, messages.handle, message_id, wait_seconds, use_ai=ai is not None)
        if not isinstance(result, messages.AskAI):
            return result
        try:
            text = await asyncio.wait_for(ai(result.prompt), ai_seconds)
        except Exception as error:
            log.warning("AI failed for message %s: %s", message_id, type(error).__name__)
            text = None
        model = None
        if isinstance(text, real_ai.Answer):
            await run_in_threadpool(on_database, real_ai.record, message_id, text.calls)
            model, text = text.calls[-1].model if text.text else None, text.text
        return await run_in_threadpool(
            on_database, messages.handle, message_id, wait_seconds, use_ai=True,
            asked=replace(result, reply=text, model=model))

    async def sweep():
        """Finishes messages that were saved before a crash."""
        # Not while the AI may still be answering, or we would pay for it twice.
        stuck_after = wait_seconds + 2 + (ai_seconds if ai else 0)
        while True:
            try:
                for message_id in await run_in_threadpool(
                        on_database, messages.unfinished, stuck_after):
                    try:
                        await handle(message_id)
                    except Exception:
                        log.exception("could not finish message %s", message_id)
            except Exception:
                log.exception("could not look for unfinished messages")
            await asyncio.sleep(sweep_seconds)

    @asynccontextmanager
    async def lifespan(_):
        await run_in_threadpool(pool.open)
        try:
            await run_in_threadpool(on_database, db.create_tables)
            sweeper = asyncio.create_task(sweep())
            try:
                yield
            finally:
                sweeper.cancel()
        finally:
            await run_in_threadpool(pool.close)

    app = FastAPI(title="Support agent", lifespan=lifespan)
    app.add_middleware(SmallBodies)
    app.include_router(staff.create_router(on_database, people))

    @app.exception_handler(psycopg.Error)
    @app.exception_handler(PoolTimeout)
    async def database_down(_, error):
        log.error("database problem: %s", type(error).__name__)
        return JSONResponse({"detail": "Temporary problem. Please send the message again."}, 503)

    @app.get("/health")
    async def health():
        await run_in_threadpool(on_database, lambda conn: conn.execute("SELECT 1"))
        return {"status": "ok"}

    @app.post("/webhook")
    async def webhook(event: Event, x_webhook_secret: Annotated[str, Header()] = ""):
        # Without a secret, anyone who finds the URL can claim any phone number.
        secret = os.environ.get("WEBHOOK_SECRET")
        if secret and not hmac.compare_digest(x_webhook_secret.encode(), secret.encode()):
            raise HTTPException(401, "wrong or missing X-Webhook-Secret")

        def problem(error, key):
            log.error("database problem: %s", type(error).__name__)
            lang = replies.language(event.text) or replies.ENGLISH
            return JSONResponse({"event_id": event.event_id, "reply": replies.say(lang, key),
                                 "action": {"type": key}}, 503)

        try:
            message_id, repeat = await run_in_threadpool(
                on_database, messages.save_message, brand=event.tenant, event_id=event.event_id,
                phone=event.sender, seq=event.seq, sent_at=event.sent_at, text=event.text)
        except messages.EventConflict:
            raise HTTPException(409, "this event_id was already used for a different message")
        except (psycopg.Error, PoolTimeout) as error:
            return problem(error, "not_saved")

        give_up = time.monotonic() + wait_seconds + 5
        while True:
            try:
                result = await handle(message_id)
            except (psycopg.Error, PoolTimeout) as error:
                return problem(error, "pending")  # saved, so the sweeper will finish it
            if result:
                return {"event_id": event.event_id, "repeat": repeat, **result}
            if time.monotonic() > give_up:
                # Still saved. The sweeper will finish it.
                return JSONResponse(
                    {"event_id": event.event_id, "repeat": repeat,
                     "reply": replies.say(replies.language(event.text) or replies.ENGLISH, "pending"),
                     "action": {"type": "pending"}}, 202)
            # No thread or connection is held while waiting.
            await asyncio.sleep(0.2)

    return app


app = create_app(ai=real_ai.from_settings())
