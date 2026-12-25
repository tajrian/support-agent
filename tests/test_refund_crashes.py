"""Needs Postgres. Real worker processes and the real mock, killed with SIGKILL."""
import os
import subprocess
import sys
import time
import unittest
import uuid
from collections import Counter
from pathlib import Path

from app import db
from app.orders import load_orders
from experiments.design_check import Provider

ROOT = Path(__file__).resolve().parent.parent
REFUNDS = 120


class Crashes(unittest.TestCase):
    def setUp(self):
        self.schema = f"test_{uuid.uuid4().hex}"
        self.conn = db.connect(autocommit=True, options=f"-c search_path={self.schema}")
        self.addCleanup(self.conn.close)
        self.conn.execute(f"CREATE SCHEMA {self.schema}")
        self.addCleanup(self.conn.execute, f"DROP SCHEMA {self.schema} CASCADE")
        db.create_tables(self.conn)
        db.save_orders(self.conn, load_orders(ROOT / "fde-data-pack" / "orders.csv")[0])
        self.conn.execute(
            "INSERT INTO refunds (brand, order_id, amount_bdt, reason, state, idempotency_key) "
            "SELECT brand, order_id, total_bdt, 'test', 'queued', brand || order_id "
            "FROM orders WHERE total_bdt IS NOT NULL ORDER BY brand, order_id LIMIT %s", (REFUNDS,))
        self.mock = Provider()
        self.addCleanup(lambda: self.mock.stop())
        self.money = {}  # every payment ever made, also before a restart
        self.worker = None
        self.addCleanup(self.kill)

    def start(self):
        base = os.environ.get("DATABASE_URL", db.LOCAL_URL)
        self.worker = subprocess.Popen(
            [sys.executable, "-B", "-m", "app.worker"], cwd=ROOT, stderr=subprocess.DEVNULL,
            env={**os.environ, "DATABASE_URL": f"{base}?options=-csearch_path%3D{self.schema}",
                 "PAYMENTS_URL": self.mock.url, "PAYMENTS_TIMEOUT": "0.7",
                 "LEASE_SECONDS": "3", "WORKERS": "6",
                 # The mock fails at random. With the usual waits, a few failures
                 # in a row on one refund outlast the deadline below.
                 "RETRY_SECONDS": "0.1"})

    def kill(self):
        if self.worker:
            self.worker.kill()
            self.worker.wait()

    def note_payments(self):
        self.money.update({r["refund_id"]: (r["tenant"], r["order_id"])
                           for r in self.mock.ledger()})

    def states(self):
        return Counter(dict(self.conn.execute("SELECT state, count(*) FROM refunds GROUP BY 1")))

    def finish(self):
        deadline = time.monotonic() + 60
        while (states := self.states()).keys() & {"queued", "sending"}:
            self.assertLess(time.monotonic(), deadline, f"never finished: {states}")
            time.sleep(0.2)
        self.note_payments()
        paid_times = Counter(self.money.values())
        ours = {(b, o) for b, o in self.conn.execute(
            "SELECT brand, order_id FROM refunds WHERE state = 'paid'")}
        print(f"\n{self._testMethodName}: {dict(states)}, "
              f"paid twice: {sum(n > 1 for n in paid_times.values())}")
        self.assertEqual([k for k, n in paid_times.items() if n > 1], [])
        # Whatever we call paid really was, and nothing paid is hidden from people.
        self.assertLessEqual(ours, set(paid_times))
        waiting = {(b, o) for b, o in self.conn.execute(
            "SELECT brand, order_id FROM refunds WHERE state = 'needs_human'")}
        self.assertLessEqual(set(paid_times), ours | waiting)
        self.assertEqual(sum(states.values()), REFUNDS)

    def test_worker_killed_again_and_again(self):
        for _ in range(6):
            self.start()
            time.sleep(1.0)
            self.kill()
        self.assertIn("sending", self.states(), "no kill landed in the middle of a refund")
        self.start()
        self.finish()

    def test_payment_service_forgets_everything(self):
        self.start()
        time.sleep(1.5)
        self.kill()
        time.sleep(0.5)  # let requests already received be recorded
        self.assertIn("sending", self.states(), "no kill landed in the middle of a refund")
        self.note_payments()
        self.mock.stop()
        self.mock.start()
        self.start()
        self.finish()


if __name__ == "__main__":
    unittest.main()
