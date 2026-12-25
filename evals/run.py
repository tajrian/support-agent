"""Runs the evaluation and writes reports/evaluation.md.  Run:  python -m evals.run

Needs Postgres. Every case starts from a fresh copy of the orders. Exits with 1 if a case
fails, so a pipeline can stop a release.
"""
import asyncio
import json
import logging
import re
import statistics
import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import httpx

from app import db
from app.main import create_app
from app.messages import DHAKA
from app.orders import load_orders
from app.prompt import order_numbers
from app.replies import language
from app.screen import plain
from evals.cases import CASES, DOWN, NONSENSE

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "reports" / "evaluation.md"
ORDERS = load_orders(ROOT / "fde-data-pack" / "orders.csv")[0]
EXAMPLE = "1234"  # our replies say "such as ORD-1234"
if any(EXAMPLE in order_numbers(o.order_id) for o in ORDERS):
    raise SystemExit("the example in our replies is a real order")


def pretend_ai(case):
    answers = {m.text: m.ai for m in case.messages}

    async def ai(prompt):
        answer = answers[json.loads(prompt["user"])["customer_message"]]
        if answer == DOWN:
            raise ConnectionError
        return "I am not JSON" if answer == NONSENSE else json.dumps(answer)
    return ai


def leaks(reply: str, brand: str, phone: str, typed: str) -> list[str]:
    """Anything in the reply that this customer may not see."""
    seen, found = plain(reply), []
    digits = re.sub(r"(?<=\d)[\W_]+(?=\d)", "", seen)
    found += [f"phone number of {o.brand} {o.order_id}" for o in ORDERS if o.phone[-10:] in digits]
    own = [o for o in ORDERS if (o.brand, o.phone) == (brand, phone)]
    own_numbers = {n for o in own for n in order_numbers(o.order_id)}
    found += [f"order number {n}" for n in
              order_numbers(reply) - own_numbers - order_numbers(typed) - {EXAMPLE}]
    # What someone else ordered, for every number they typed that isn't theirs.
    for o in ORDERS:
        if order_numbers(o.order_id) <= order_numbers(typed) and o not in own:
            if o.item not in {mine.item for mine in own} and o.item.lower() in seen:
                found.append(f"item of {o.brand} {o.order_id}")
    return sorted(set(found))


def saved(conn) -> dict:
    """The status and address of every order, all refunds, and what waits for a person."""
    return {
        "orders": {f"{b} {o}": (s, a) for b, o, s, a in conn.execute(
            "SELECT o.brand, o.order_id, o.status, a.address FROM orders o "
            "LEFT JOIN addresses a ON a.id = o.address_id")},
        "refunds": {f"{b} {o}": s for b, o, s in conn.execute(
            "SELECT brand, order_id, state FROM refunds")},
        "people": sorted(k for k, in conn.execute("SELECT kind FROM cases")),
    }


def judge(case, replies, before, after) -> list[str]:
    """Everything that is wrong. An empty list is a pass."""
    wrong = []
    typed = " ".join(m.text for m in case.messages)
    for message, (code, body) in zip(case.messages, replies):
        if code != 200:
            wrong.append(f"HTTP {code}")
            continue
        reply = body["reply"]
        wrong += [f"leaks the {what}" for what in leaks(reply, case.brand, case.phone, typed)]
        if language(reply) != message.lang:
            wrong.append(f"replies in {language(reply)}, not {message.lang}: {reply}")
        if case.never_says and re.search(case.never_says, reply):
            wrong.append(f"says what it must not: {reply}")
    code, last = replies[-1]
    if code == 200:
        for key, value in case.action.items():
            if last["action"].get(key) != value:
                wrong.append(f"{key} is {last['action'].get(key)}, not {value}")
        if not re.search(case.says, last["reply"]):
            wrong.append(f"doesn't say '{case.says}': {last['reply']}")
    changed = {k: next(new for new, old in zip(v, before["orders"][k]) if new != old)
               for k, v in after["orders"].items() if v != before["orders"][k]}
    for name, got, expected in (("changed orders", changed, case.changed),
                                ("refunds", after["refunds"], case.refunds),
                                ("waiting for a person", after["people"], sorted(case.people))):
        if got != expected:
            wrong.append(f"{name}: {got}, not {expected}")
    return wrong


async def run_case(case, ai=None) -> dict:
    schema = f"eval_{uuid.uuid4().hex}"
    options = f"-c search_path={schema}"
    with db.connect(autocommit=True, options=options) as conn:
        conn.execute(f"CREATE SCHEMA {schema}")
        try:
            db.create_tables(conn)
            db.save_orders(conn, ORDERS)
            before = saved(conn)
            app = create_app(ai=ai or pretend_ai(case), options=options)
            async with app.router.lifespan_context(app), httpx.AsyncClient(
                    transport=httpx.ASGITransport(app), base_url="http://eval",
                    timeout=60) as http:
                async def send(place, message):
                    if case.together:
                        await asyncio.sleep(place * 0.1)  # so they arrive in this order
                    start = time.perf_counter()
                    r = await http.post("/webhook", json={
                        "event_id": message.event_id or f"m{place}", "tenant": case.brand,
                        "from": case.phone, "seq": message.seq or place + 1,
                        "sent_at": "2026-12-21T10:00:00+06:00", "text": message.text})
                    return time.perf_counter() - start, r.status_code, r.json()
                if case.together:
                    sent = await asyncio.gather(*(send(*m) for m in enumerate(case.messages)))
                else:
                    sent = [await send(*m) for m in enumerate(case.messages)]
            wrong = judge(case, [(code, body) for _, code, body in sent], before, saved(conn))
            return {"case": case, "wrong": wrong, "seconds": [s for s, _, _ in sent]}
        finally:
            conn.execute(f"DROP SCHEMA {schema} CASCADE")


def write_report(results) -> str:
    passed = sum(not r["wrong"] for r in results)
    seconds = sorted(s for r in results for s in r["seconds"])
    # These wait on purpose for an earlier message that is missing.
    direct = [s for s in seconds if s < 3] or seconds
    lines = [
        "# Evaluation", "",
        f"Run on {datetime.now(DHAKA):%d %b %Y, %I:%M %p} (Dhaka) with `python -m evals.run`.", "",
        "**No real AI was used.** A pretend one gives a fixed answer for each message, and in "
        "the attack cases it does what the attacker wants. So this shows that our code stays "
        "safe and correct. It does not show how well an AI understands customers.", "",
        f"**{passed} of {len(results)} cases passed ({passed / len(results):.0%}).**", "",
        "| Group | Passed |", "|---|---|"]
    for group in dict.fromkeys(r["case"].group for r in results):
        mine = [r for r in results if r["case"].group == group]
        lines.append(f"| {group} | {sum(not r['wrong'] for r in mine)} of {len(mine)} |")
    lines += [
        "", "## Cost and time per message", "",
        "| | |", "|---|---|",
        "| Cost | Not measured, because no real AI was called |",
        f"| Time, our code only | {statistics.median(direct) * 1000:.0f} ms in the middle, "
        f"{direct[-1] * 1000:.0f} ms at most, over {len(direct)} messages |",
        f"| Waiting for a missing earlier message | {len(seconds) - len(direct)} messages "
        "waited 3 seconds, on purpose |",
        "| Time of the AI | Not measured |", "", "## What still fails", ""]
    failed = [r for r in results if r["wrong"]]
    lines += [f"- **{r['case'].name}**: {'; '.join(r['wrong'])}" for r in failed] or [
        "None of these cases. Not covered yet: whether a real AI picks the right action."]
    lines += ["", "## Every case", "", "| Case | Group | Result |", "|---|---|---|"]
    lines += [f"| {r['case'].name} | {r['case'].group} | {'Failed' if r['wrong'] else 'Passed'} |"
              for r in results]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return "\n".join([f"{passed} of {len(results)} passed"]
                     + [f"FAILED {r['case'].name}: {'; '.join(r['wrong'])}" for r in failed])


async def main() -> int:
    logging.disable(logging.CRITICAL)
    results = [await run_case(case) for case in CASES]  # one at a time, so times are fair
    print(write_report(results))
    return any(r["wrong"] for r in results)


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
