"""Design experiment, not application code.

Runs four refund retry strategies against the unmodified mock_payments.py,
then checks the database rules for races (SQLite stands in for Postgres).

Run from the repo root:  python3 -B experiments/design_check.py
"""
import json, socket, sqlite3, subprocess, sys, threading, time
import urllib.error, urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

MOCK = Path(__file__).resolve().parent.parent / "fde-data-pack" / "mock_payments.py"
ORDERS, TRIES, TIMEOUT = 200, 12, 1.0


class Provider:
    """Starts and stops the mock on a free local port."""

    def __init__(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.start()

    def start(self):
        self.proc = subprocess.Popen(
            [sys.executable, "-B", str(MOCK)], env={"PORT": str(self.port)},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                self.ledger()
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError("mock did not start")

    def stop(self):
        self.proc.kill()
        self.proc.wait()

    def ledger(self, order_id=None):
        query = f"?tenant=t&order_id={order_id}" if order_id else ""
        with urllib.request.urlopen(f"{self.url}/refunds{query}", timeout=5) as r:
            return json.load(r)["refunds"]

    def pay(self, order_id, key):
        """Returns 'paid', 'clean' (429/500) or 'unknown' (no usable answer)."""
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        body = json.dumps({"tenant": "t", "order_id": order_id, "amount_bdt": 500})
        req = urllib.request.Request(f"{self.url}/refund", body.encode(), headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT):
                return "paid"
        except urllib.error.HTTPError as e:
            return "clean" if e.code in (429, 500) else "unknown"
        except OSError:
            return "unknown"


def finish(provider, strategy, order_id, first):
    """Continues a refund whose first attempt ended with `first`."""
    key = None if strategy == "A" else f"key-{order_id}"
    result, unsure = first, first == "unknown"
    for _ in range(TRIES):
        if result == "paid":
            return "paid"
        if strategy in "CD":
            if provider.ledger(order_id):
                return "paid"
            if strategy == "D" and unsure:
                return "human"
        result = provider.pay(order_id, key)
        unsure = unsure or result == "unknown"
    return "paid" if result == "paid" else "human"


def run(strategy, restart):
    provider = Provider()
    try:
        ids = [f"o{i}" for i in range(ORDERS)]
        key = lambda i: None if strategy == "A" else f"key-{i}"
        with ThreadPoolExecutor(8) as pool:
            first = list(pool.map(lambda i: provider.pay(i, key(i)), ids))
            money = {}
            if restart:  # provider forgets everything it has paid
                money.update({r["refund_id"]: r["order_id"] for r in provider.ledger()})
                provider.stop()
                provider.start()
            ends = Counter(pool.map(lambda p: finish(provider, strategy, *p), zip(ids, first)))
        money.update({r["refund_id"]: r["order_id"] for r in provider.ledger()})
        times_paid = Counter(money.values())
        return sum(n > 1 for n in times_paid.values()), ends["human"]
    finally:
        provider.stop()


def race(db_path, sql, args_for, workers=2):
    """Runs the same write from several connections at once; returns rows changed."""
    gate = threading.Barrier(workers)

    def one(n):
        con = sqlite3.connect(db_path, timeout=10)
        gate.wait()
        try:
            with con:
                return con.execute(sql, args_for(n)).rowcount
        except sqlite3.IntegrityError:
            return 0
        finally:
            con.close()

    with ThreadPoolExecutor(workers) as pool:
        return sum(pool.map(one, range(workers)))


def database_checks(rounds=200):
    import tempfile
    # Temporary database inside the repo's experiments folder, removed afterwards.
    with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
        db = str(Path(tmp) / "t.db")
        con = sqlite3.connect(db)
        con.executescript("""
            CREATE TABLE refunds (brand TEXT, order_id TEXT, state TEXT, by TEXT,
                                  UNIQUE (brand, order_id));
            CREATE TABLE messages (brand TEXT, event_id TEXT, UNIQUE (brand, event_id));
        """)
        bad = Counter()
        for i in range(rounds):
            oid = f"o{i}"
            if race(db, "INSERT INTO refunds VALUES ('aurora', ?, 'awaiting_decision', NULL)",
                    lambda n: (oid,)) != 1:
                bad["two requests, one refund row"] += 1
            if race(db, "UPDATE refunds SET state='queued', by=? "
                        "WHERE order_id=? AND state='awaiting_decision'",
                    lambda n: (f"approver{n}", oid)) != 1:
                bad["two approvers, one approval"] += 1
            if race(db, "INSERT INTO messages VALUES ('aurora', ?)", lambda n: (oid,)) != 1:
                bad["same message twice, handled once"] += 1
        con.close()
    for name in ("two requests, one refund row", "two approvers, one approval",
                 "same message twice, handled once"):
        print(f"  {name:36} {'FAIL' if bad[name] else 'PASS'} ({rounds} rounds)")


if __name__ == "__main__":
    names = {"A": "retry until it works, no key",
             "B": "retry with the same fixed key",
             "C": "check GET first, then retry with key",
             "D": "ours: unsure + empty GET -> human"}
    for restart in (False, True):
        print(f"\nProvider {'RESTARTS midway' if restart else 'stays up'} ({ORDERS} orders)")
        print(f"  {'strategy':40} {'paid twice':>10} {'to human':>9}")
        for s, name in names.items():
            twice, human = run(s, restart)
            print(f"  {s}. {name:37} {twice:>10} {human:>9}")
    print("\nDatabase rules")
    database_checks()
