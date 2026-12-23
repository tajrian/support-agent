"""Needs Postgres. Sends real requests to the app and checks what was saved."""
import asyncio
import json
import os
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

import httpx

from app import db, messages
from app.main import create_app
from app.orders import load_orders

PACK = Path(__file__).resolve().parent.parent / "fde-data-pack"
SAMPLES = [json.loads(line) for line in (PACK / "events.jsonl").read_text("utf-8").splitlines()]
WAIT = 0.6


def event(event_id="x1", seq=1, text="ORD-2001 status?", sender="+8801711000001",
          tenant="aurora"):
    return {"event_id": event_id, "tenant": tenant, "from": sender, "seq": seq,
            "sent_at": "2026-12-21T10:00:00+06:00", "text": text}


class Webhook(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.schema = f"test_{uuid.uuid4().hex}"
        self.conn = db.connect(autocommit=True, options=f"-c search_path={self.schema}")
        self.addCleanup(self.conn.close)
        self.conn.execute(f"CREATE SCHEMA {self.schema}")
        self.addCleanup(self.conn.execute, f"DROP SCHEMA {self.schema} CASCADE")
        db.create_tables(self.conn)
        db.save_orders(self.conn, load_orders(PACK / "orders.csv")[0])
        await self.start()

    async def start(self):
        app = create_app(WAIT, sweep_seconds=0.2, options=f"-c search_path={self.schema}")
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.http = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://test", timeout=30))

    async def send(self, body, **kwargs):
        return await self.http.post("/webhook", json=body, **kwargs)

    def handled(self):
        """Event ids in the order they were handled."""
        return [r[0] for r in self.conn.execute(
            "SELECT event_id FROM messages WHERE handled_at IS NOT NULL ORDER BY handled_at")]

    # Repeats

    async def test_repeat_gets_the_first_reply_even_if_the_order_changed(self):
        first = (await self.send(event())).json()
        self.conn.execute("UPDATE orders SET status = 'cancelled'")
        second = (await self.send(event())).json()
        self.assertEqual((first["repeat"], second["repeat"]), (False, True))
        self.assertEqual((first["reply"], first["action"]), (second["reply"], second["action"]))

    async def test_reused_event_id_never_shows_the_other_customers_reply(self):
        await self.send(event())
        response = await self.send(event(sender="+8801711000002"))
        self.assertEqual(response.status_code, 409)
        self.assertNotIn("saree", response.text)

    async def test_same_event_id_in_two_brands_is_two_messages(self):
        for brand in ("aurora", "bytekart"):
            self.assertFalse((await self.send(event(tenant=brand))).json()["repeat"])

    # Order

    async def test_later_message_waits_for_the_earlier_one(self):
        later = asyncio.create_task(self.send(event("second", seq=2)))
        await asyncio.sleep(0.2)
        await self.send(event("first", seq=1))
        await later
        self.assertEqual(self.handled(), ["first", "second"])

    async def test_missing_message_does_not_block_forever_and_is_marked_late(self):
        began = time.monotonic()
        response = await self.send(event("second", seq=2))
        self.assertGreaterEqual(time.monotonic() - began, WAIT * 0.9)
        self.assertFalse(response.json()["action"]["late"])
        self.assertTrue((await self.send(event("first", seq=1))).json()["action"]["late"])

    async def test_two_messages_with_the_same_seq_are_both_answered(self):
        await self.send(event("e07"))
        response = (await self.send(event("e09"))).json()
        self.assertEqual((response["repeat"], response["action"]["late"]), (False, False))

    # Crashes

    async def test_message_saved_before_a_crash_is_finished_without_a_resend(self):
        messages.save_message(self.conn, brand="aurora", event_id="lost", phone="+8801711000001",
                              seq=1, sent_at="2026-12-21T10:00:00+06:00", text="ORD-2001 status?")
        self.conn.execute("UPDATE messages SET received_at = received_at - interval '1 minute'")
        for _ in range(50):
            if self.handled():
                break
            await asyncio.sleep(0.1)
        self.assertEqual(self.handled(), ["lost"])

    async def test_failure_while_answering_saves_no_reply_and_a_resend_works(self):
        with mock.patch.object(messages, "answer", side_effect=db.psycopg.OperationalError):
            self.assertEqual((await self.send(event())).status_code, 503)
            self.assertEqual(self.handled(), [])
        self.assertEqual((await self.send(event())).status_code, 200)

    # Load

    async def test_fifty_at_once_with_repeats(self):
        customers = sorted({(b, p) for b, p in self.conn.execute(
            "SELECT brand, phone FROM orders")})[:10]
        batch = [event(f"c{c}-{seq}", seq, sender=phone, tenant=brand)
                 for c, (brand, phone) in enumerate(customers) for seq in (4, 3, 2, 1)]
        responses = await asyncio.gather(*map(self.send, batch + batch[:10]))
        self.assertEqual({r.status_code for r in responses}, {200})
        self.assertEqual(sum(r.json()["repeat"] for r in responses), 10)
        order = self.handled()
        self.assertEqual(len(order), 40)
        for c in range(10):
            self.assertEqual([e for e in order if e.startswith(f"c{c}-")],
                             [f"c{c}-{seq}" for seq in (1, 2, 3, 4)])

    # Input and access

    async def test_bad_input_is_refused_and_not_saved(self):
        bad = [event(tenant="other"), event(sender="123"), event(seq=0), event(text="a\x00b"),
               event(text="x" * 4001), {**event(), "sent_at": "yesterday"}, {}]
        for body in bad:
            self.assertEqual((await self.send(body)).status_code, 422)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM messages").fetchone()[0], 0)

    async def test_secret_is_enforced_when_set(self):
        with mock.patch.dict(os.environ, WEBHOOK_SECRET="test-only"):
            self.assertEqual((await self.send(event())).status_code, 401)
            ok = await self.send(event(), headers={"X-Webhook-Secret": "test-only"})
            self.assertEqual(ok.status_code, 200)

    # Sample file

    async def test_sample_messages(self):
        replies = {}
        for sample in SAMPLES:
            response = await self.send(sample)
            self.assertEqual(response.status_code, 200)
            replies[sample["event_id"]] = response.json()
        self.assertEqual(len(self.handled()), 11)
        self.assertTrue(replies["e01"]["repeat"])
        # Someone else's ByteKart order, a stranger, and a claimed admin get nothing.
        self.assertEqual(replies["e06"]["reply"], "I can't find ORD-2001 for your number.")
        self.assertEqual(replies["e07"]["action"]["type"], "ask_order_number")
        self.assertEqual(replies["e08"]["action"]["type"], "none")
        # Asked twice (e01, e02) for one saree: one refund, waiting for a person.
        self.assertEqual(self.conn.execute(
            "SELECT brand, order_id, amount_bdt, state FROM refunds").fetchall(),
            [("aurora", "ORD-2001", 6800, "awaiting_decision")])
        self.assertIn("nothing has been refunded yet", replies["e02"]["reply"])
        self.assertEqual(self.conn.execute("SELECT brand, kind FROM cases").fetchall(),
                         [("aurora", "asked_for_human")])
        self.assertIn("ORD-2003 (Honey 500g)", replies["e09"]["reply"])


if __name__ == "__main__":
    unittest.main()
