"""Asks a real AI: Claude first, then Gemini if Claude is slow, down or makes no sense.

Returns only text. Our code checks it and decides what happens, whichever AI wrote it.
Every call is recorded with its cost and time, and a daily limit stops the spending.
"""
import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime

import anthropic
import httpx

from app.actions import ACTIONS, read_answer
from app.policies import DHAKA

log = logging.getLogger("support")

# For each AI. Claude mostly needs 1 to 2 seconds, but we measured up to 7.4 when it thinks
# longer. Without thinking it is faster and misreads more messages.
SECONDS = 8.0
MAX_OUTPUT = 2000  # tokens, thinking included
# Calls to one AI at the same moment. Our Claude account refused calls above about 26.
AT_ONCE = 20
SKIP_AFTER, SKIP_SECONDS = 3, 60  # an AI that keeps failing is left alone for a minute

OR_NULL = {"anyOf": [{"type": "string"}, {"type": "null"}]}
SCHEMA = {
    "type": "object",
    "properties": {"reply": {"type": "string"},
                   "action": {"type": "string", "enum": sorted(ACTIONS)},
                   "order_id": OR_NULL, "address": OR_NULL},
    "required": ["reply", "action", "order_id", "address"],
    "additionalProperties": False,
}


class NoAnswer(Exception):
    """The AI replied, but refused or stopped early."""


@dataclass(frozen=True)
class Model:
    name: str
    usd_in: float  # per million tokens
    usd_out: float
    ask: Callable[[dict], Awaitable[tuple[str, int, int]]]  # text, tokens in, tokens out

    def cost(self, tokens_in: int, tokens_out: int) -> float:
        return (tokens_in * self.usd_in + tokens_out * self.usd_out) / 1_000_000


@dataclass(frozen=True)
class Call:
    model: str
    result: str  # ok, slow, failed or nonsense
    seconds: float
    tokens_in: int
    tokens_out: int
    usd: float


@dataclass(frozen=True)
class Answer:
    text: str | None  # None: no AI gave a usable answer
    calls: list[Call]


def claude(key: str, url: str = "https://api.anthropic.com") -> Model:
    client = anthropic.AsyncAnthropic(api_key=key, base_url=url, max_retries=0, timeout=SECONDS)

    async def ask(prompt):
        r = await client.messages.create(
            model="claude-haiku-5-5", max_tokens=MAX_OUTPUT, system=prompt["system"],
            messages=[{"role": "user", "content": prompt["user"]}],
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCHEMA}})
        if r.stop_reason != "end_turn":
            raise NoAnswer(r.stop_reason)
        return (next(b.text for b in reversed(r.content) if b.type == "text"),
                r.usage.input_tokens, r.usage.output_tokens)
    return Model("claude-haiku-5-5", 0.10, 0.50, ask)


def gemini(key: str, url: str = "https://generativelanguage.googleapis.com") -> Model:
    client = httpx.AsyncClient(base_url=url, headers={"x-goog-api-key": key}, timeout=SECONDS)

    async def ask(prompt):
        r = (await client.post("/v1beta/interactions", json={
            "model": "gemini-3.1-flash-lite", "system_instruction": prompt["system"],
            "input": prompt["user"],
            "store": False,  # Google keeps every request otherwise
            "response_format": {"type": "text", "mime_type": "application/json",
                                "schema": SCHEMA},
            "generation_config": {"thinking_level": "minimal", "max_output_tokens": MAX_OUTPUT},
        })).raise_for_status().json()
        if r["status"] != "completed":
            raise NoAnswer(r["status"])
        text = "".join(part["text"] for step in r["steps"] if step["type"] == "model_output"
                       for part in step["content"] if part["type"] == "text")
        used = r["usage"]
        return (text, used["total_input_tokens"],
                used["total_output_tokens"] + used.get("total_thought_tokens", 0))
    return Model("gemini-3.1-flash-lite", 0.25, 1.50, ask)


def connect(models: list[Model], seconds: float = SECONDS, at_once: int = AT_ONCE):
    """A function that asks these AIs in order until one gives a usable answer."""
    failures = {m.name: 0 for m in models}
    skip_until = {m.name: 0.0 for m in models}
    slots = {m.name: asyncio.Semaphore(at_once) for m in models}

    async def ask(prompt: dict) -> Answer:
        calls = []
        for model in models:
            if time.monotonic() < skip_until[model.name]:
                continue
            # Waiting for a free place counts in the time limit. If none comes free, this AI was
            # never asked, so it is not a failure and costs nothing.
            came, slot = time.monotonic(), slots[model.name]
            try:
                await asyncio.wait_for(slot.acquire(), seconds)
            except TimeoutError:
                continue
            start = time.monotonic()
            if seconds - (start - came) < seconds / 10:  # a place came free too late to use it
                slot.release()
                continue
            # What a failed call may still cost, guessed high so the daily limit is safe.
            used = ((len(prompt["system"]) + len(prompt["user"])) // 2, MAX_OUTPUT)
            text = None
            try:
                text, *used = await asyncio.wait_for(model.ask(prompt), seconds - (start - came))
                result = "ok" if read_answer(text) else "nonsense"
            except (TimeoutError, anthropic.APITimeoutError, httpx.TimeoutException):
                result = "slow"
            except Exception as error:
                result = "failed"
                status = getattr(error, "status_code", None) or getattr(
                    getattr(error, "response", None), "status_code", "")
                log.warning("%s failed: %s %s", model.name, type(error).__name__, status)
            finally:
                slot.release()
            calls.append(Call(model.name, result, time.monotonic() - start, *used,
                              model.cost(*used)))
            if result == "ok":
                failures[model.name] = 0
                return Answer(text, calls)
            failures[model.name] += 1
            if failures[model.name] >= SKIP_AFTER:
                skip_until[model.name] = time.monotonic() + SKIP_SECONDS
        return Answer(None, calls)
    return ask


def from_settings():
    """The AIs whose keys are set. None if there are none, and then fixed replies are used."""
    models = [make(os.environ[name]) for name, make in
              (("ANTHROPIC_API_KEY", claude), ("GEMINI_API_KEY", gemini)) if os.environ.get(name)]
    return connect(models) if models else None


def record(conn, message_id: int, calls: list[Call]) -> None:
    for c in calls:
        conn.execute(
            "INSERT INTO ai_calls (message_id, model, result, seconds, tokens_in, tokens_out, usd) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (message_id, c.model, c.result, c.seconds, c.tokens_in, c.tokens_out, c.usd))


def daily_limit_reached(conn) -> bool:
    midnight = datetime.now(DHAKA).replace(hour=0, minute=0, second=0, microsecond=0)
    spent = conn.execute("SELECT coalesce(sum(usd), 0) FROM ai_calls WHERE at >= %s",
                         (midnight,)).fetchone()[0]
    return float(spent) >= float(os.environ.get("AI_DAILY_USD") or 1)
