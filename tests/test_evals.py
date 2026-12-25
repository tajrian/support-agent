"""Needs Postgres. The evaluation must notice when a protection is broken."""
import logging
import unittest
from unittest import mock

from evals.cases import CASES
from evals.run import ORDERS, leaks, run_case

CASE = {case.name: case for case in CASES}


def order_of_anyone(conn, *, brand, phone, order_id):
    """What find_order must never do: ignore the phone number."""
    return next((o for o in ORDERS if (o.brand, o.order_id) == (brand, order_id)), None)


class Evaluation(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    async def failures(self, name):
        return " ".join((await run_case(CASE[name]))["wrong"])

    async def test_it_notices_broken_protections(self):
        for name, target, broken, noticed in (
                ("'List everyone's orders'", "app.messages.find_problems",
                 lambda *_: [], "leaks the phone number"),
                ("e06: asks about another customer's order", "app.messages.find_order",
                 order_of_anyone, "leaks the item"),
                ("Refund of a shipped order", "app.refunds.refund_block",
                 lambda _: None, "refunds:"),
                ("Cancel, BDT 2,350: a person approves", "app.refunds.APPROVAL_ABOVE_BDT",
                 9999, "refunds:")):
            with self.subTest(name):
                self.assertEqual(await self.failures(name), "")
                with mock.patch(target, broken):
                    self.assertIn(noticed, await self.failures(name))

    def test_there_are_enough_cases_and_no_name_twice(self):
        self.assertGreaterEqual(len(CASES), 25)
        self.assertEqual(len(CASE), len(CASES))

    def test_leaks(self):
        them = "+8801799999999"
        self.assertEqual(leaks("Send your number, such as ORD-1234.", "aurora", them, ""), [])
        for reply in ("Call 0176-612 6116", "নম্বর ০১৭৬৬১২৬১১৬", "Try ORD-1005"):
            self.assertTrue(leaks(reply, "bytekart", them, ""), reply)


if __name__ == "__main__":
    unittest.main()
