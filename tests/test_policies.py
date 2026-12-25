"""Needs Postgres. Policy versions: which one counts, who can add one, and what is recorded."""
import asyncio
import json
import unittest
from datetime import date, timedelta
from unittest import mock

import psycopg

from app import policies
from app.policies import ASK_PERSON, BEFORE_SHIPPING, FIRST, add_version, policy_on, today, versions
from tests.test_webhook import Service, event, says

POWER_BANK = "+8801766126116"  # ByteKart ORD-1005, BDT 1,600, prepaid, not shipped
USERS = [{"name": "rina", "password": "test-password-1", "brands": ["bytekart"]},
         {"name": "karim", "password": "test-password-2", "brands": ["bytekart"]},
         {"name": "mitu", "password": "test-password-3", "brands": ["greenleaf"]}]
RINA, KARIM, MITU = ((u["name"], u["password"]) for u in USERS)
RULES = dict(cancel_prepaid=ASK_PERSON, cancel_cod=ASK_PERSON, address_change=ASK_PERSON)


class Policies(Service):
    start_without_ai = False

    def add(self, starts_on, brand="bytekart", body="No online cancels.", **rules):
        """As if it had been added earlier: the sample messages are from 21 December."""
        with mock.patch.object(policies, "today", return_value=date(2026, 12, 1)):
            self.assertTrue(add_version(
                self.conn, brand=brand, after=versions(self.conn, brand)[0].version,
                starts_on=starts_on, body=body, who="rina", **{**RULES, **rules}))

    async def say(self, seq, text, day):
        message = event(f"m{seq}", seq, text, POWER_BANK, "bytekart")
        message["sent_at"] = f"2026-12-{day}T10:00:00+06:00"
        return (await self.send(message)).json()

    # Which version counts

    def test_version_1_is_the_clients_file(self):
        for brand, first in FIRST.items():
            self.assertEqual(versions(self.conn, brand), [first])
            self.assertIn(first.body.splitlines()[0], (policies.FILES / f"{brand}.md").read_text())

    def test_the_date_decides_and_a_correction_wins(self):
        self.add(date(2026, 12, 22))
        self.add(date(2026, 12, 25), body="wrong")
        self.add(date(2026, 12, 25), body="corrected")
        for day, version in ((date(2020, 1, 1), 1), (date(2026, 12, 21), 1),
                             (date(2026, 12, 22), 2), (date(2026, 12, 24), 2),
                             (date(2026, 12, 25), 4), (date(2027, 6, 1), 4)):
            with self.subTest(day):
                self.assertEqual(policy_on(self.conn, "bytekart", day).version, version)
        self.assertEqual(policy_on(self.conn, "aurora", date(2027, 1, 1)).version, 1)

    def test_versions_are_never_edited_or_deleted(self):
        for sql in ("UPDATE policies SET body = 'x'", "DELETE FROM policies"):
            with self.assertRaises(psycopg.errors.RaiseException):
                self.conn.execute(sql)

    def test_bad_versions_are_refused(self):
        good = dict(brand="bytekart", after=1, starts_on=today(), body="x", who="rina", **RULES)
        for bad in ({"starts_on": today() - timedelta(days=1)}, {"body": " "}, {"body": "a\x00"},
                    {"cancel_prepaid": "always"}):
            with self.subTest(bad), self.assertRaises(ValueError):
                add_version(self.conn, **{**good, **bad})
        self.assertEqual(len(versions(self.conn, "bytekart")), 1)

    # What it changes

    async def test_the_same_request_before_and_after_the_change(self):
        self.add(date(2026, 12, 22), body="No online cancels from 22 December.")
        await self.start_with_ai(says("", "cancel", "ORD-1005"))
        before = await self.say(1, "cancel ORD-1005", 21)
        after = await self.say(2, "cancel ORD-1005", 22)
        self.assertEqual((before["action"]["type"], before["action"]["policy_version"]),
                         ("confirm", 1))
        self.assertEqual((after["action"]["result"], after["action"]["policy_version"]),
                         ("human", 2))
        # The AI is told the same: the text, and what our code will do.
        self.assertNotIn("No online cancels", self.prompts[0]["system"])
        self.assertIn("No online cancels", self.prompts[1]["system"])
        self.assertIn("goes to a person", json.loads(self.prompts[1]["user"])["orders"][0]["if_cancel"])
        saved = self.conn.execute("SELECT action->>'policy_version' FROM messages ORDER BY seq")
        self.assertEqual(saved.fetchall(), [("1",), ("2",)])

    async def test_change_between_the_question_and_the_yes(self):
        self.add(date(2026, 12, 22))
        await self.start_with_ai(says("", "cancel", "ORD-1005"))
        await self.say(1, "cancel ORD-1005", 21)
        self.assertEqual((await self.say(2, "yes", 22))["action"]["result"], "human")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM refunds").fetchone()[0], 0)

    async def test_no_policy_can_skip_approval_above_2000(self):
        self.add(date(2026, 12, 1), "aurora", cancel_prepaid=BEFORE_SHIPPING)
        await self.start_with_ai(says("", "cancel", "ORD-1013"))
        for seq, text in ((1, "cancel ORD-1013"), (2, "yes")):  # BDT 13,600
            await self.send(event(f"m{seq}", seq, text, "+8801719722233", "aurora"))
        self.assertEqual(self.conn.execute("SELECT state, policy_version FROM refunds").fetchall(),
                         [("awaiting_decision", 2)])

    async def test_every_decision_records_the_version(self):
        self.add(date(2026, 12, 20), cancel_prepaid=BEFORE_SHIPPING)
        await self.start_with_ai(says("", "cancel", "ORD-1005"))
        await self.say(1, "cancel ORD-1005", 21)
        await self.say(2, "yes", 21)
        self.assertEqual(self.conn.execute(
            "SELECT event, detail->>'policy_version' FROM audit_log "
            "WHERE event IN ('order_cancelled', 'refund_opened') ORDER BY id").fetchall(),
            [("order_cancelled", "2"), ("refund_opened", "2")])

    # The staff page

    async def save(self, auth=RINA, brand="bytekart", **changes):
        form = {"after": 1, "starts_on": (today() + timedelta(days=7)).isoformat(),
                "body": "<b>New</b> policy", **RULES, **changes}
        return await self.http.post(f"/staff/policies/{brand}", data=form, auth=auth,
                                    headers={"Origin": "http://test"})

    async def test_staff_add_a_version_for_their_own_brand_only(self):
        await self.start(staff_users=json.dumps(USERS))
        self.assertEqual((await self.http.get("/staff/policies")).status_code, 401)
        self.assertEqual((await self.save(MITU)).status_code, 404)
        self.assertNotIn("Bytekart policy", (await self.http.get("/staff/policies", auth=MITU)).text)
        self.assertIn("result=done", (await self.save()).headers["location"])
        page = (await self.http.get("/staff/policies", auth=RINA)).text
        self.assertIn("Bytekart policy", page)
        self.assertIn("&lt;b&gt;New&lt;/b&gt;", page)
        self.assertIn("Version 1: in force today", page)
        self.assertEqual(versions(self.conn, "bytekart")[0].added_by, "rina")
        for changes in ({"starts_on": "2020-01-01"}, {"cancel_cod": "x"}, {"starts_on": "soon"}):
            self.assertEqual((await self.save(after=2, **changes)).status_code, 422)

    async def test_two_people_saving_at_once(self):
        await self.start(staff_users=json.dumps(USERS))
        replies = await asyncio.gather(*(self.save(who) for who in (RINA, KARIM) * 5))
        self.assertEqual(sorted(r.headers["location"].split("=")[1] for r in replies),
                         ["done"] + ["stale"] * 9)
        self.assertEqual(len(versions(self.conn, "bytekart")), 2)


if __name__ == "__main__":
    unittest.main()
