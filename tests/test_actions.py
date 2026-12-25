"""Needs Postgres. Cancel and address change, with a pretend AI choosing the action."""
import asyncio
import json
import unittest

import psycopg

from app import db
from app.actions import ALLOWED, HUMAN, REFUSED, address_rule, cancel_rule, read_answer
from app.orders import Order
from app.policies import FIRST
from tests.test_webhook import Service, event, says

NEW = "House 7, Road 11, Banani"
PHONE, OTHER = "+8801711000003", "+8801711000001"


def order(brand="bytekart", status="placed", payment="card", flags=()):
    return Order(brand, "ORD-1", PHONE, "Item", 1, 1000, None, status, payment, None, flags)


class Rules(unittest.TestCase):
    def test_cancel(self):
        for brand, payment, results in (
                ("bytekart", "card", (ALLOWED, ALLOWED, REFUSED, REFUSED)),
                ("bytekart", "COD", (ALLOWED, ALLOWED, REFUSED, REFUSED)),
                ("greenleaf", "COD", (ALLOWED, ALLOWED, ALLOWED, REFUSED)),
                ("greenleaf", "bKash", (HUMAN,) * 4),
                ("aurora", "COD", (HUMAN,) * 4)):
            for status, result in zip(("placed", "packed", "shipped", "delivered"), results):
                with self.subTest(brand=brand, payment=payment, status=status):
                    self.assertEqual(cancel_rule(order(brand, status, payment), FIRST[brand])[0], result)

    def test_address(self):
        for brand, status, result in (
                ("bytekart", "placed", ALLOWED), ("bytekart", "packed", ALLOWED),
                ("bytekart", "shipped", REFUSED), ("bytekart", "delivered", REFUSED),
                ("greenleaf", "placed", HUMAN), ("aurora", "placed", HUMAN)):
            with self.subTest(brand=brand, status=status):
                self.assertEqual(address_rule(order(brand, status), FIRST[brand])[0], result)

    def test_bad_order_data_goes_to_a_person(self):
        for rule in (cancel_rule, address_rule):
            self.assertEqual(rule(order(status=None, flags=("no_status",)), FIRST["bytekart"])[0], HUMAN)
            self.assertEqual(rule(order(flags=("bad_total",)), FIRST["bytekart"])[0], HUMAN)

    def test_ai_answers(self):
        fenced = read_answer(f"```json\n{says('Hi', 'cancel', 'ord ২০০১')}\n```")
        self.assertEqual((fenced.action, fenced.order_id), ("cancel", "ORD-2001"))
        for bad in ("", "Hi", "[]", "null", '{"reply": "Hi"}',
                    '{"reply": 1, "action": "none"}',
                    '{"reply": "x", "action": "cancel", "order_id": 5}'):
            self.assertIsNone(read_answer(bad), bad)


class Actions(Service):
    start_without_ai = False  # its sweeper would answer messages meant for the AI

    def make(self, status="placed", payment="card", total=1600, brand="bytekart",
             order_id="ORD-2001"):
        self.conn.execute(
            "INSERT INTO orders (brand, order_id, phone, item, qty, total_bdt, status, payment) "
            "VALUES (%(b)s, %(o)s, %(p)s, 'Mouse', 1, %(t)s, %(s)s, %(y)s) "
            "ON CONFLICT (brand, order_id) DO UPDATE SET phone = %(p)s, total_bdt = %(t)s, "
            "status = %(s)s, payment = %(y)s",
            {"b": brand, "o": order_id, "p": PHONE, "t": total, "s": status, "y": payment})

    async def say(self, seq, text, sender=PHONE, brand="bytekart"):
        response = await self.send(event(f"{sender}-{seq}", seq, text, sender, brand))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def status(self, brand="bytekart"):
        return self.conn.execute("SELECT status FROM orders WHERE brand = %s "
                                 "AND order_id = 'ORD-2001'", (brand,)).fetchone()[0]

    def refunds(self):
        return self.conn.execute("SELECT brand, order_id, amount_bdt, state FROM refunds").fetchall()

    def address(self):
        row = self.conn.execute(
            "SELECT a.address FROM orders o JOIN addresses a ON a.id = o.address_id "
            "WHERE o.brand = 'bytekart' AND o.order_id = 'ORD-2001'").fetchone()
        return row and row[0]

    # Cancel

    async def test_cancel_waits_for_yes_and_then_refunds_once(self):
        self.make()
        await self.start_with_ai(says("Your order has been cancelled.", "cancel"))
        first = await self.say(1, "cancel my order ORD-2001")
        self.assertIn('Reply "yes"', first["reply"])
        self.assertEqual((self.status(), self.refunds(), self.cases()), ("placed", [], []))
        second = await self.say(2, "yes")
        self.assertEqual(second["action"]["result"], "cancelled")
        self.assertEqual(second["reply"], "Your order ORD-2001 has been cancelled. Your refund "
                         "for ORD-2001 is being processed. You don't need to ask again.")
        self.assertEqual(self.status(), "cancelled")
        await self.say(2, "yes")  # the same delivery again
        self.assertEqual((await self.say(3, "yes"))["action"]["result"], "already_cancelled")
        self.assertEqual(self.refunds(), [("bytekart", "ORD-2001", 1600, "queued")])
        self.assertEqual(self.cases(), [("order_cancelled",)])

    async def test_cancel_above_2000_waits_for_approval_and_cod_has_no_refund(self):
        for seq, payment, words in ((1, "bKash", "needs a person's approval"),
                                    (3, "COD", "nothing to refund")):
            self.conn.execute("DELETE FROM refunds")
            self.make(payment=payment, total=2001)
            await self.start_with_ai(says("Her number is 01711000001", "cancel"))
            await self.say(seq, "cancel ORD-2001")
            self.assertIn(words, (await self.say(seq + 1, "yes"))["reply"])
            self.assertEqual([r[3] for r in self.refunds()],
                             ["awaiting_decision"] if payment == "bKash" else [])

    async def test_refund_before_shipping_asks_to_cancel_first(self):
        self.make()
        await self.start_with_ai(says("", "refund_request"), says("", "cancel", None))
        first = await self.say(1, "refund ORD-2001")
        self.assertIn("only if you cancel it first", first["reply"])
        self.assertEqual((self.status(), self.refunds()), ("placed", []))
        self.assertIn("being processed", (await self.say(2, "yes"))["reply"])
        self.assertEqual(self.refunds(), [("bytekart", "ORD-2001", 1600, "queued")])

    async def test_refund_where_the_policy_is_silent_reaches_staff_after_the_yes(self):
        self.make(brand="aurora", total=13600)
        await self.start_with_ai(says("", "refund_request"), says("", "cancel", None))
        first = await self.say(1, "refund ORD-2001", brand="aurora")
        self.assertIn("only if you cancel it first", first["reply"])
        self.assertEqual(self.cases(), [])
        self.assertIn("who will decide", (await self.say(2, "yes", brand="aurora"))["reply"])
        self.assertEqual((self.cases(), self.refunds()), ([("cancel_request",)], []))

    async def test_refund_without_a_status_needs_help_and_is_not_for_approval(self):
        self.make(status=None)
        await self.start_with_ai(says("", "refund_request"))
        self.assertIn("to our team", (await self.say(1, "refund ORD-2001"))["reply"])
        self.assertEqual((self.cases(), self.refunds()), ([("refund_request",)], []))

    async def test_refund_after_shipping_or_a_cancelled_cod_order_is_refused(self):
        await self.start_with_ai(says("", "refund_request"))
        for seq, status, payment, words in ((1, "shipped", "card", "can't be refunded now"),
                                            (2, "cancelled", "COD", "no money was taken")):
            self.make(status, payment)
            self.assertIn(words, (await self.say(seq, "refund ORD-2001"))["reply"])
        self.assertEqual(self.refunds(), [])

    async def test_no_or_another_question_drops_the_waiting_cancel(self):
        self.make()
        await self.start_with_ai(says("", "cancel"), says("Okay, I won't.", "none", None),
                                 says("", "cancel"))
        await self.say(1, "cancel ORD-2001")
        waiting = await self.say(2, "no")
        self.assertEqual(json.loads(self.prompts[1]["user"])["waiting_for_yes"]["action"], "cancel")
        self.assertEqual(waiting["reply"], "Okay, I won't.")
        self.assertEqual((await self.say(3, "yes"))["action"]["type"], "confirm")
        self.assertEqual(self.status(), "placed")

    async def test_rules_are_checked_again_at_yes(self):
        self.make()
        await self.start_with_ai(says("Your order has been cancelled.", "cancel"))
        await self.say(1, "cancel ORD-2001")
        self.make(status="shipped")
        result = await self.say(2, "yes")
        self.assertIn("already shipped", result["reply"])
        self.assertEqual((self.status(), self.refunds()), ("shipped", []))

    async def test_order_that_ships_while_the_ai_answers_is_not_cancelled(self):
        self.make()
        await self.start_with_ai(says("Your order has been cancelled.", "cancel"), delay=0.2)
        await self.say(1, "cancel ORD-2001")
        task = asyncio.create_task(self.say(2, "yes"))
        await asyncio.sleep(0.1)
        self.make(status="shipped")
        result = await task
        self.assertIn("already shipped", result["reply"])

    async def test_what_the_policy_does_not_cover_goes_to_a_person(self):
        self.make(brand="aurora")
        await self.start_with_ai(says("A person will decide.", "cancel"))
        result = await self.say(1, "cancel ORD-2001", brand="aurora")
        self.assertEqual(result["action"]["result"], HUMAN)
        self.assertEqual((self.status("aurora"), self.cases()), ("placed", [("cancel_request",)]))

    async def test_someone_elses_order_looks_like_a_missing_one(self):
        self.make()
        await self.start_with_ai(says("Cancelled!", "cancel"),
                                 says("Cancelled!", "cancel", "ORD-9999"),
                                 says("Changed!", "address_change", "ORD-2001", NEW))
        theirs = await self.say(1, "cancel ORD-2001", OTHER)
        missing = await self.say(2, "cancel ORD-9999", OTHER)
        self.assertEqual(theirs["reply"].replace("2001", "9999"), missing["reply"])
        await self.say(3, f"send ORD-2001 to {NEW}", OTHER)
        self.assertEqual((self.status(), self.address()), ("placed", None))

    async def test_unclear_order_is_asked_for(self):
        self.make()
        self.make(order_id="ORD-2009")
        await self.start_with_ai(says("Done", "cancel", None))
        self.assertIn("Which order", (await self.say(1, "cancel it"))["reply"])

    async def test_ai_can_not_pick_the_order_for_a_refund(self):
        self.make()
        await self.start_with_ai(says("On it.", "refund_request"))
        result = await self.say(1, "refund everything")
        self.assertEqual((result["action"]["type"], self.refunds()), ("ask_order_number", []))

    async def test_failure_halfway_undoes_the_cancel(self):
        self.make()
        await self.start_with_ai(says("Your order has been cancelled.", "cancel"))
        await self.say(1, "cancel ORD-2001")
        self.conn.execute("ALTER TABLE refunds ADD CONSTRAINT broken CHECK (amount_bdt < 0)")
        with self.assertRaises(AssertionError):
            await self.say(2, "yes")
        self.assertEqual((self.status(), self.cases()), ("placed", []))
        self.conn.execute("ALTER TABLE refunds DROP CONSTRAINT broken")
        for _ in range(100):  # finished later without a resend
            if self.refunds():
                break
            self.conn.execute("UPDATE messages SET received_at = received_at - interval '9 s'")
            await asyncio.sleep(0.1)
        self.assertEqual((self.status(), len(self.refunds())), ("cancelled", 1))

    async def test_result_is_told_in_the_customers_language(self):
        for seq, text, yes, words in (
                (1, "ORD-2001 cancel korte chai", "ha", "ORD-2001 batil kora hoyeche"),
                (3, "ORD-2001 বাতিল করুন", "হ্যাঁ", "ORD-2001 বাতিল করা হয়েছে")):
            self.make(payment="COD")
            await self.start_with_ai(says("", "cancel"))
            await self.say(seq, text)
            self.assertIn(words, (await self.say(seq + 1, yes))["reply"])

    # Unclear messages

    async def test_unclear_message_is_asked_about_once_and_then_goes_to_a_person(self):
        await self.start_with_ai(says("What?", "unclear", None))
        first = await self.say(1, "eta thik na")
        self.assertIn("order number ta, jemon ORD-1234", first["reply"])
        self.assertEqual(self.cases(), [])
        second = await self.say(2, "bujhlen na?")
        self.assertEqual(second["action"]["type"], "handover")
        # Whatever they add now belongs to the open request.
        self.assertEqual((await self.say(3, "hmm"))["action"]["type"], "handover")
        self.assertEqual(self.cases(), [("message_unclear",)])

    async def test_clear_answer_to_our_question_is_handled_normally(self):
        self.make(status="delivered")
        await self.start_with_ai(says("", "unclear", None),
                                 says("A person will check it.", "refund_request"))
        await self.say(1, "there is a problem")
        await self.say(2, "ORD-2001 arrived broken, I want my money back")
        self.assertEqual(self.refunds(), [("bytekart", "ORD-2001", 1600, "awaiting_decision")])
        self.assertIn("there is a problem", self.prompts[1]["user"])

    # Order of messages

    async def test_late_cancel_does_not_override_a_newer_message(self):
        """Samples e04 and e05, on an order that has not shipped."""
        self.make()
        await self.start_with_ai(says("", "address_change", None, NEW), says("", "cancel"))
        newer = await self.say(2, f"actually don't cancel, just change the address to {NEW}")
        self.assertIn(NEW, newer["reply"])
        older = await self.say(1, "cancel my monitor order ORD-2001")
        self.assertEqual((older["action"]["result"], older["action"]["late"]), ("late", True))
        self.assertEqual((self.status(), self.cases()), ("placed", [("cancel_request",)]))

    # Address change

    async def test_address_change_keeps_the_old_address(self):
        self.make()
        second = "Flat 2, Road 5, Mirpur"
        await self.start_with_ai(
            says("", "address_change", "ORD-2001", NEW), says("", "address_change", None),
            says("", "address_change", "ORD-2001", second), says("", "address_change", None))
        await self.say(1, f"ORD-2001 send to {NEW}")
        self.assertIsNone(self.address())
        self.assertIn(NEW, (await self.say(2, "yes"))["reply"])
        self.assertEqual(self.address(), NEW)
        await self.say(3, f"ORD-2001 to {second} instead")
        await self.say(4, "yes")
        self.assertEqual(self.address(), second)
        self.assertEqual(self.conn.execute("SELECT address FROM addresses ORDER BY id").fetchall(),
                         [(NEW,), (second,)])
        # Two tasks: the second must not be hidden behind the first.
        self.assertEqual(self.cases(), [("address_changed",)] * 2)

    async def test_ai_can_not_invent_or_swap_an_address(self):
        self.make()
        await self.start_with_ai(says("", "address_change", "ORD-2001", "House 9, Gulshan"),
                                 says("", "address_change", "ORD-2001", NEW),
                                 says("", "address_change", "ORD-2001", "House 9, Gulshan"))
        self.assertIn("full new address", (await self.say(1, "change my address"))["reply"])
        await self.say(2, NEW)
        await self.say(3, "yes")
        self.assertIsNone(self.address())

    async def test_database_refuses_another_customers_address_and_edits(self):
        self.make()
        other, = self.conn.execute("INSERT INTO addresses (brand, phone, address) VALUES "
                                   "('bytekart', %s, %s) RETURNING id", (OTHER, NEW)).fetchone()
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.conn.execute("UPDATE orders SET address_id = %s WHERE brand = 'bytekart' "
                              "AND order_id = 'ORD-2001'", (other,))
        with self.assertRaises(psycopg.errors.RaiseException):
            self.conn.execute("UPDATE addresses SET address = 'Somewhere else'")

    async def test_tables_can_be_created_again(self):
        db.create_tables(self.conn)


if __name__ == "__main__":
    unittest.main()
