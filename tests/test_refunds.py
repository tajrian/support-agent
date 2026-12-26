"""Needs Postgres. A scripted payment service gives one failure at a time."""
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psycopg

from app import db
from app.orders import Order, load_orders
from app.refunds import NotAllowed, decide, open_refund, refund_block, refund_key
from app.worker import Unavailable, Worker

CSV = Path(__file__).resolve().parent.parent / "fde-data-pack" / "orders.csv"
SAREE = dict(brand="aurora", phone="+8801711000001", order_id="ORD-2001")  # 6,800, delivered


class Crash(BaseException):
    """Stands for the process dying at that exact point."""


class Script:
    """`pays` lists answers to pay(). Anything else that moves money is recorded."""

    def __init__(self, *pays, down=0):
        self.pays, self.down, self.ledger, self.sent = list(pays), down, [], []

    def find(self, brand, order_id):
        if self.down:
            self.down -= 1
            raise Unavailable("down")
        return [r for r in self.ledger if (r["tenant"], r["order_id"]) == (brand, order_id)]

    def record(self, brand, order_id, amount):
        self.ledger.append({"tenant": brand, "order_id": order_id, "amount_bdt": amount,
                            "refund_id": uuid.uuid4().hex})

    def pay(self, brand, order_id, amount, key):
        self.sent.append(key)
        answer = self.pays.pop(0)
        if answer in ("accepted", "paid but slow", "paid then crash", "paid wrong amount"):
            self.record(brand, order_id, amount + (answer == "paid wrong amount"))
        if answer.endswith("crash"):
            raise Crash
        return {"accepted": ("accepted", ""), "not_paid": ("not_paid", "HTTP 500"),
                "paid wrong amount": ("accepted", "")}.get(answer, ("unclear", "ReadTimeout"))


class Refunds(unittest.TestCase):
    def setUp(self):
        self.schema = f"test_{uuid.uuid4().hex}"
        self.conn = self.open()
        self.conn.execute(f"CREATE SCHEMA {self.schema}")
        self.addCleanup(self.conn.execute, f"DROP SCHEMA {self.schema} CASCADE")
        db.create_tables(self.conn)
        db.save_orders(self.conn, load_orders(CSV)[0])

    def open(self):
        conn = db.connect(autocommit=True, options=f"-c search_path={self.schema}")
        self.addCleanup(conn.close)
        return conn

    def queue_saree(self):
        refund = open_refund(self.conn, **SAREE, reason="damaged").refund_id
        self.assertTrue(decide(self.conn, refund, approve=True, who="Rina", brands=["aurora"]))
        return refund

    def work(self, script, crash=False):
        """Runs a fresh worker until nothing is left, skipping the waiting times."""
        worker = Worker(self.conn, script, retry_seconds=0)
        for _ in range(60):
            # Moved back, because the clock of a database in Docker can jump back a little.
            self.conn.execute("UPDATE refunds SET lease_until = NULL, "
                              "next_try_at = next_try_at - interval '1 minute'")
            try:
                if not worker.run_once():
                    return
            except Crash:
                self.assertTrue(crash, "unexpected crash")
                return
        self.fail("the worker never finished")

    def state(self):
        return self.conn.execute("SELECT state FROM refunds").fetchone()[0]

    def events(self):
        return [r[0] for r in self.conn.execute("SELECT event FROM audit_log ORDER BY id")]


class Opening(Refunds):
    def cancel(self, brand, order_id):
        phone = self.conn.execute(
            "UPDATE orders SET status = 'cancelled' WHERE brand = %s AND order_id = %s "
            "RETURNING phone", (brand, order_id)).fetchone()[0]
        return open_refund(self.conn, brand=brand, phone=phone, order_id=order_id,
                           reason="cancelled", cancelled_by_us=True)

    def test_small_prepaid_order_we_cancelled_is_automatic(self):
        self.assertEqual(self.cancel("bytekart", "ORD-1005").state, "queued")  # 1,600 bKash

    def test_above_2000_needs_a_person_even_when_we_cancelled(self):
        self.assertEqual(self.cancel("bytekart", "ORD-1002").state, "awaiting_decision")  # 2,350

    def test_exactly_2000_is_automatic_and_2001_is_not(self):
        for order_id, total, state in (("ORD-1005", 2000, "queued"),
                                       ("ORD-1007", 2001, "awaiting_decision")):
            self.conn.execute("UPDATE orders SET total_bdt = %s WHERE brand = 'bytekart' "
                              "AND order_id = %s", (total, order_id))
            self.assertEqual(self.cancel("bytekart", order_id).state, state)

    def test_customer_claims_always_need_a_person(self):
        small = dict(brand="aurora", phone="+8801711000002", order_id="ORD-2002")  # 1,450
        self.assertEqual(open_refund(self.conn, **small, reason="return").state,
                         "awaiting_decision")

    def test_cash_on_delivery_not_delivered_has_nothing_to_refund(self):
        self.assertEqual(open_refund(self.conn, brand="greenleaf", phone="+8801711000001",
                                     order_id="ORD-2003", reason="x").result, "no_money_taken")

    def test_negative_total_goes_to_a_person_without_a_refund(self):
        self.assertEqual(open_refund(self.conn, brand="aurora", phone="01763241552",
                                     order_id="ORD-1005", reason="x").result, "no_total")

    def test_which_orders_can_be_refunded(self):
        statuses = ("placed", "packed", "shipped", "delivered", "cancelled", None)
        for payment, results in (
                ("card", ("not_cancelled", "not_cancelled", "on_the_way", None, None, "no_status")),
                ("COD", ("no_money_taken",) * 3 + (None, "no_money_taken", "no_status"))):
            for status, result in zip(statuses, results):
                with self.subTest(payment=payment, status=status):
                    order = Order("aurora", "ORD-1", "+8801711000001", "Item", 1, 1000, None,
                                  status, payment, None, ())
                    self.assertEqual(refund_block(order), result)

    def set_status(self, status, order_id="ORD-1005", brand="bytekart"):
        return dict(brand=brand, order_id=order_id, phone=self.conn.execute(
            "UPDATE orders SET status = %s WHERE brand = %s AND order_id = %s RETURNING phone",
            (status, brand, order_id)).fetchone()[0])

    def test_staff_can_not_approve_what_the_rules_block(self):
        order = self.set_status("cancelled")
        refund = open_refund(self.conn, **order, reason="x").refund_id
        for status in ("placed", "packed", "shipped", None):
            self.set_status(status)
            with self.subTest(status), self.assertRaises(NotAllowed):
                decide(self.conn, refund, approve=True, who="Rina", brands=["bytekart"])
            self.assertEqual(self.state(), "awaiting_decision")
        self.set_status("cancelled")
        self.assertTrue(decide(self.conn, refund, approve=True, who="Rina", brands=["bytekart"]))

    def test_order_that_ships_during_the_click_is_not_approved(self):
        order = self.set_status("cancelled")
        refund = open_refund(self.conn, **order, reason="x").refund_id
        other = self.open()
        with ThreadPoolExecutor(1) as pool:
            with self.conn.transaction():
                self.set_status("shipped")
                click = pool.submit(decide, other, refund, approve=True, who="Rina",
                                    brands=["bytekart"])
                time.sleep(0.3)
                self.assertFalse(click.done())  # it waits for the change
            with self.assertRaises(NotAllowed):
                click.result(5)
        self.assertEqual(self.state(), "awaiting_decision")

    def test_only_a_refund_that_can_be_approved_is_opened(self):
        for status, result in (("placed", "not_cancelled"), ("shipped", "on_the_way"),
                               (None, "no_status")):
            order = self.set_status(status)
            self.assertEqual(open_refund(self.conn, **order, reason="x").result, result)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM refunds").fetchone()[0], 0)
        self.assertEqual(self.cancel("bytekart", "ORD-1005").state, "queued")

    def test_someone_elses_order_opens_nothing(self):
        other = {**SAREE, "brand": "bytekart"}
        self.assertEqual(open_refund(self.conn, **other, reason="x").result, "not_found")
        self.assertEqual(self.events(), [])

    def test_audit_log_keeps_the_phone_that_asked(self):
        open_refund(self.conn, **SAREE, reason="x")
        self.assertEqual(self.conn.execute(
            "SELECT detail->>'phone' FROM audit_log WHERE event = 'refund_opened'").fetchall(),
            [("+8801711000001",)])

    def test_asking_ten_times_at_once_opens_one(self):
        conns = [self.open() for _ in range(10)]
        with ThreadPoolExecutor(10) as pool:
            results = list(pool.map(lambda c: open_refund(c, **SAREE, reason="x").result, conns))
        self.assertEqual(sorted(results), ["exists"] * 9 + ["opened"])

    def test_two_approvers_at_once(self):
        refund = open_refund(self.conn, **SAREE, reason="x").refund_id
        conns = [self.open() for _ in range(10)]
        with ThreadPoolExecutor(10) as pool:
            wins = list(pool.map(lambda p: decide(p[1], refund, approve=p[0] % 2 == 0,
                                                  who=f"person {p[0]}",
                                                  brands=["aurora"], note="no"), enumerate(conns)))
        self.assertEqual(sum(wins), 1)
        self.assertEqual(len(self.events()), 2)

    def test_audit_log_can_not_be_changed(self):
        open_refund(self.conn, **SAREE, reason="x")
        for sql in ("DELETE FROM audit_log", "UPDATE audit_log SET actor = 'me'"):
            with self.assertRaises(psycopg.errors.RaiseException):
                self.conn.execute(sql)


class Paying(Refunds):
    def check(self, script, state, paid, sends):
        self.queue_saree()
        self.work(script)
        self.assertEqual((self.state(), len(script.ledger), len(script.sent)),
                         (state, paid, sends))
        self.assertLessEqual(set(script.sent), {refund_key("aurora", "ORD-2001")})

    def test_paid_first_time(self):
        self.check(Script("accepted"), "paid", 1, 1)

    def test_nothing_is_paid_before_approval_or_after_rejection(self):
        refund = open_refund(self.conn, **SAREE, reason="x").refund_id
        script = Script()
        self.work(script)
        decide(self.conn, refund, approve=False, who="Rina", brands=["aurora"], note="worn")
        self.work(script)
        self.assertEqual((self.state(), script.sent), ("rejected", []))

    def test_clear_failures_are_retried(self):
        self.check(Script("not_paid", "not_paid", "accepted"), "paid", 1, 3)

    def test_endless_clear_failures_reach_a_person(self):
        self.check(Script(*["not_paid"] * 20), "needs_human", 0, 8)

    def test_slow_answer_is_found_and_not_sent_again(self):
        self.check(Script("paid but slow"), "paid", 1, 1)

    def test_unclear_with_no_record_reaches_a_person_and_is_not_sent_again(self):
        self.check(Script("unclear"), "needs_human", 0, 1)

    def test_already_refunded_elsewhere_is_never_sent(self):
        script = Script()
        script.record("aurora", "ORD-2001", 6800)
        self.check(script, "paid", 1, 0)

    def test_wrong_amount_reaches_a_person(self):
        self.check(Script("paid wrong amount"), "needs_human", 1, 1)

    def test_service_down_before_sending_just_waits(self):
        self.check(Script("accepted", down=5), "paid", 1, 1)

    def test_service_down_after_an_unclear_send_reaches_a_person(self):
        self.queue_saree()
        script = Script("unclear")
        script.pay_then_down = script.pay

        def pay(*args):
            script.down = 99
            return script.pay_then_down(*args)
        script.pay = pay
        self.work(script)
        self.assertEqual((self.state(), len(script.sent)), ("needs_human", 1))

    def test_crash_after_paying_is_finished_by_the_next_worker(self):
        self.queue_saree()
        script = Script("paid then crash")
        self.work(script, crash=True)
        self.assertEqual(self.state(), "sending")
        self.work(script)
        self.assertEqual((self.state(), len(script.ledger), len(script.sent)), ("paid", 1, 1))

    def test_crash_with_no_record_is_never_sent_again(self):
        for name, forget in (("never arrived", False), ("service restarted", True)):
            with self.subTest(name):
                self.conn.execute("TRUNCATE refunds")
                self.queue_saree()
                script = Script("paid then crash" if forget else "crash")
                self.work(script, crash=True)
                script.ledger.clear()
                self.work(script)
                self.assertEqual((self.state(), len(script.sent)), ("needs_human", 1))

    def test_worker_that_lost_its_lease_can_not_send(self):
        self.queue_saree()
        script = Script("accepted")
        slow = Worker(self.conn, script)
        held = slow._claim()
        self.conn.execute("UPDATE refunds SET lease_until = NULL")
        Worker(self.conn, script).run_once()
        slow._send({**held})
        self.assertEqual((self.state(), len(script.sent)), ("paid", 1))
        self.assertEqual(self.events().count("refund_paid"), 1)


if __name__ == "__main__":
    unittest.main()
