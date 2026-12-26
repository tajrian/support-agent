"""Load test against a running service: 50 messages at once, then two approvers clicking at once.

    python load_test.py                 (see README.md for starting a separate copy)

Only talks HTTP, like the real chat platform and staff would, and writes reports/load_test.md.
It needs a freshly loaded database, because it uses up refunds. Exits with 1 if a check fails.

Settings: WEB_URL, PAYMENTS_URL (empty: the payment check is skipped), REPORT (the file name) and
two staff logins in STAFF_USERS, in the same form as the service reads.
"""
import asyncio
import json
import os
import re
import statistics
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.orders import load_orders

ROOT = Path(__file__).resolve().parent
REPORT = ROOT / "reports" / os.environ.get("REPORT", "load_test.md")
WEB = os.environ.get("WEB_URL", "http://127.0.0.1:8000").rstrip("/")
PAYMENTS = os.environ.get("PAYMENTS_URL", "http://127.0.0.1:9000").rstrip("/")
DIFFERENT, REPEATS, REFUNDS, ASK_TWICE = 40, 10, 15, 5
FINISHED = {"paid", "rejected", "needs human"}
RUN = uuid.uuid4().hex[:8]


def messages() -> tuple[list[dict], list]:
    """40 different messages and 10 repeats, and the orders whose refund is asked for."""
    one_each = {}
    for order in load_orders(ROOT / "fde-data-pack" / "orders.csv")[0]:
        if not order.flags and order.status == "delivered":
            one_each.setdefault((order.brand, order.phone), order)
    chosen = list(one_each.values())
    refunds, questions = chosen[:REFUNDS], chosen[REFUNDS:]
    questions = questions[:DIFFERENT - REFUNDS - ASK_TWICE]

    def message(order, text, seq=1):
        return {"event_id": f"load-{RUN}-{order.brand}-{order.phone[-10:]}-{seq}",
                "tenant": order.brand, "from": order.phone, "seq": seq,
                "sent_at": datetime.now(timezone.utc).isoformat(), "text": text}
    batch = [message(o, f"{o.order_id} is damaged, refund please") for o in refunds]
    batch += [message(o, f"Refund {o.order_id} now", 2) for o in refunds[:ASK_TWICE]]
    batch += [message(o, f"What is the status of {o.order_id}?") for o in questions]
    assert len(batch) == DIFFERENT, "not enough delivered orders in the file"
    return batch + batch[:REPEATS], refunds


async def timed(request):
    start = time.perf_counter()
    response = await request
    return time.perf_counter() - start, response


async def approvals(http, login) -> dict:
    """Refunds waiting for a decision: (brand, order) and page address."""
    page = (await http.get("/staff", auth=login)).raise_for_status().text
    section = page.split("Needs help")[0]
    return {(brand, order): url for url, order, brand in re.findall(
        r'href="(/staff/refunds/\d+)">([^<]+)</a></td><td>([^<]+)</td>', section)}


async def state_of(http, login, url) -> str:
    page = (await http.get(url, auth=login)).raise_for_status().text
    return re.search(r"<th>State</th><td>([^<,]+)", page)[1].strip()


async def main() -> int:
    people = [(u["name"], u["password"]) for u in json.loads(os.environ.get("STAFF_USERS") or "[]")]
    if len(people) < 2:
        sys.exit("STAFF_USERS needs two people who may see all brands")
    anna, omar = people[:2]
    checks, notes = [], []

    def check(name, ok, detail):
        checks.append((name, bool(ok), detail))

    limits = httpx.Limits(max_connections=60, max_keepalive_connections=60)
    async with httpx.AsyncClient(base_url=WEB, timeout=60, limits=limits) as http:
        (await http.get("/health")).raise_for_status()
        batch, refunds = messages()
        wanted = {(o.brand, o.order_id) for o in refunds}

        # 1. 50 messages at the same moment
        start = time.perf_counter()
        sent = await asyncio.gather(*(timed(http.post("/webhook", json=m)) for m in batch))
        everything = time.perf_counter() - start
        times = sorted(t for t, _ in sent)
        codes = Counter(r.status_code for _, r in sent)
        check("Every message got a reply", codes == {200: len(batch)}, f"HTTP {dict(codes)}")
        if set(codes) != {200}:
            return report(checks, times, everything, notes)
        bodies = [r.json() for _, r in sent]
        by_id = {}
        for body in bodies:
            by_id.setdefault(body["event_id"], []).append(body)
        first = sum(not b["repeat"] for b in bodies)
        used = Counter(b["action"].get("ai_model") for b in bodies if not b["repeat"])
        gave_up = sum("ai_problems" in b["action"] for b in bodies if not b["repeat"])
        if used.keys() - {None} or gave_up:
            notes.append("**A real AI read the messages.** Answered by " + ", ".join(
                f"{name}: {n}" for name, n in used.most_common() if name)
                + f". No usable AI answer: {gave_up} (these get a safe fixed reply or a person).")
        else:
            notes.append("No real AI was connected, so its time is not included.")
        check("Repeated messages were handled once", first == DIFFERENT,
              f"{first} handled, {len(bodies) - first} recognised as repeats")
        check("A repeat got the same reply", all(
            len({(b["reply"], json.dumps(b["action"], sort_keys=True)) for b in same}) == 1
            for same in by_id.values()), f"{REPEATS} messages sent twice")

        waiting = await approvals(http, anna)
        opened = {key: url for key, url in waiting.items() if key in wanted}
        check("One refund per order", set(opened) == wanted and len(set(opened.values())) == REFUNDS,
              f"{REFUNDS + ASK_TWICE} requests, plus repeats, for {REFUNDS} orders opened "
              f"{len(opened)} refunds")

        # 2. Two people click on the same refund at the same moment, on all refunds at once
        def click(login, url, choice):
            return http.post(f"{url}/decide", auth=login, headers={"Origin": WEB},
                             data={"choice": choice, "note": "load test"})
        pairs = [(url, "approve", "approve" if i % 3 else "reject")
                 for i, url in enumerate(opened.values())]
        clicks = await asyncio.gather(*(asyncio.gather(
            click(anna, url, a), click(omar, url, b)) for url, a, b in pairs))
        results = [sorted(r.headers.get("location", str(r.status_code)).split("=")[-1]
                          for r in pair) for pair in clicks]
        check("Only one of two clicks counted", results == [["already", "done"]] * REFUNDS,
              f"{len(pairs)} refunds, each clicked by two people")

        # 3. Let the payments finish
        start, states = time.perf_counter(), {}
        while time.perf_counter() - start < 180:
            states = {key: await state_of(http, anna, url) for key, url in opened.items()}
            if set(states.values()) <= FINISHED:
                break
            await asyncio.sleep(1)
        took = time.perf_counter() - start
        check("Every refund finished", set(states.values()) <= FINISHED,
              ", ".join(f"{n} {s}" for s, n in sorted(Counter(states.values()).items()))
              + f", after {took:.0f} seconds")
        if PAYMENTS:
            async with httpx.AsyncClient(base_url=PAYMENTS, timeout=30) as provider:
                ledger = (await provider.get("/refunds")).raise_for_status().json()["refunds"]
            paid = Counter((r["tenant"], r["order_id"]) for r in ledger)
            paid = {key: paid[key] for key in wanted}
            check("No order was paid twice", max(paid.values()) <= 1,
                  f"the payment service shows {sum(paid.values())} payments for "
                  f"{sum(n > 0 for n in paid.values())} orders")
            check("Paid only if approved, and we know about every payment", all(
                (n == 1 if states.get(key) == "paid" else n == 0 if states.get(key) != "needs human" else True)
                for key, n in paid.items()), "our records compared with the payment service")
        else:
            notes.append("The payment service was not reachable from here, so its own list was "
                         "not checked.")
    return report(checks, times, everything, notes)


def report(checks, times, everything, notes) -> int:
    now = datetime.now(timezone(timedelta(hours=6)))
    passed = all(ok for _, ok, _ in checks)
    ms = lambda seconds: f"{seconds * 1000:,.0f} ms"  # noqa: E731
    lines = [
        "# Load test", "",
        f"Run on {now:%d %b %Y, %I:%M %p} (Dhaka) with `python load_test.py` against {WEB}, "
        "over HTTP, with the unmodified payment mock.", "",
        f"**{'Everything passed.' if passed else 'Something failed.'}**", "",
        f"{DIFFERENT} different messages and {REPEATS} repeats were sent at the same moment. "
        "Then two people clicked on every refund at the same moment.", "",
        "| Check | Result | Seen |", "|---|---|---|"]
    lines += [f"| {name} | {'Passed' if ok else 'FAILED'} | {detail} |" for name, ok, detail in checks]
    lines += [
        "", "## Time for a reply, with 50 at once", "", "| | |", "|---|---|",
        f"| In the middle | {ms(statistics.median(times))} |",
        f"| 95 of 100 are faster than | {ms(times[max(0, -(-len(times) * 95 // 100) - 1)])} |",
        f"| Slowest | {ms(times[-1])} |", f"| All 50 answered in | {ms(everything)} |", "",
        "\n\n".join(notes)]
    REPORT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(f"{'ok    ' if ok else 'FAILED'} {name}: {detail}" for name, ok, detail in checks))
    print(f"times: middle {ms(statistics.median(times))}, slowest {ms(times[-1])}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
