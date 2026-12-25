"""Pays queued refunds.  Run:  python -m app.worker

Rules that stop a double payment:
- `sending` is saved before the payment service is called.
- Every send is preceded by a check, and carries the order's fixed key.
- After an unclear result the refund is only ever checked, never sent again.
  If the check finds nothing, a person takes over.
"""
import logging
import os
import signal
import threading
import uuid

import httpx
from psycopg.rows import dict_row

from app import db
from app.refunds import audit

log = logging.getLogger("worker")


class Unavailable(Exception):
    """The payment service gave no usable answer to a question."""


class Payments:
    """Client for mock_payments.py."""

    def __init__(self, url: str, timeout: float):
        self.http = httpx.Client(base_url=url, timeout=timeout)

    def find(self, brand: str, order_id: str) -> list[dict]:
        try:
            response = self.http.get("/refunds", params={"tenant": brand, "order_id": order_id})
            response.raise_for_status()
            return list(response.json()["refunds"])
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise Unavailable(type(error).__name__) from error

    def pay(self, brand: str, order_id: str, amount: int, key: str) -> tuple[str, str]:
        """Returns (outcome, detail). Outcome is one of:

        accepted   it says it paid
        not_paid   this attempt certainly paid nothing
        unclear    it may have paid
        """
        try:
            response = self.http.post(
                "/refund", headers={"Idempotency-Key": key},
                json={"tenant": brand, "order_id": order_id, "amount_bdt": amount})
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            return "not_paid", type(error).__name__  # the request never left
        except httpx.HTTPError as error:
            return "unclear", type(error).__name__
        if response.status_code == 200:
            return "accepted", "HTTP 200"
        if response.status_code in (429, 500):
            return "not_paid", f"HTTP {response.status_code}"
        return "unclear", f"HTTP {response.status_code}"


class Worker:
    def __init__(self, conn, payments, *, lease_seconds=20.0, retry_seconds=0.5,
                 max_attempts=8, max_failed_checks=10):
        self.conn, self.payments = conn, payments
        self.lease_seconds, self.retry_seconds = lease_seconds, retry_seconds
        self.max_attempts, self.max_failed_checks = max_attempts, max_failed_checks

    def run_once(self) -> bool:
        """Moves one refund forward. False means there was nothing to do."""
        refund = self._claim()
        if not refund:
            return False
        if refund["state"] == "queued":
            self._send(refund)
        else:
            # Someone saved `sending` and never came back.
            self._log(refund, "found_unfinished")
            self._check(refund)
        return True

    def _claim(self) -> dict | None:
        with self.conn.cursor(row_factory=dict_row) as cur:
            return cur.execute(
                "UPDATE refunds SET lease_token = %s, "
                "  lease_until = clock_timestamp() + %s * interval '1 second' "
                "WHERE id = (SELECT id FROM refunds WHERE state IN ('queued', 'sending') "
                "  AND next_try_at <= clock_timestamp() "
                "  AND (lease_until IS NULL OR lease_until < clock_timestamp()) "
                "  ORDER BY next_try_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *",
                (uuid.uuid4(), self.lease_seconds)).fetchone()

    def _send(self, refund):
        try:
            found = self.payments.find(refund["brand"], refund["order_id"])
        except Unavailable as error:
            # Nothing was sent, so trying again later is safe.
            return self._later(refund, "queued", "check_failed", str(error))
        if found:
            return self._settle_from(refund, found)
        # Only if we still hold it, with time left to finish the call.
        if not self._move(refund, "sending", "sending", "attempts = attempts + 1",
                          "AND state = 'queued' AND lease_until > clock_timestamp() "
                          "+ %s * interval '1 second'", (self.lease_seconds / 2,)):
            return
        refund["attempts"] += 1
        outcome, detail = self.payments.pay(refund["brand"], refund["order_id"],
                                            refund["amount_bdt"], refund["idempotency_key"])
        if outcome == "not_paid":
            if refund["attempts"] >= self.max_attempts:
                self._human(refund, f"not paid after {refund['attempts']} tries: {detail}")
            else:
                self._later(refund, "queued", "attempt_failed", detail)
            return
        self._log(refund, f"answer_{outcome}", answer=detail)
        self._check(refund)

    def _check(self, refund):
        """For a refund that may have been paid. Must never lead to a send."""
        try:
            found = self.payments.find(refund["brand"], refund["order_id"])
        except Unavailable as error:
            if refund["failed_checks"] + 1 >= self.max_failed_checks:
                return self._human(refund, "may have been paid, and the payment service "
                                           "can't be asked")
            return self._later(refund, "sending", "check_failed", str(error),
                               "failed_checks = failed_checks + 1")
        if found:
            self._settle_from(refund, found)
        else:
            self._human(refund, "may have been paid, but the payment service has no record")

    def _settle_from(self, refund, found):
        match = (len(found) == 1 and found[0].get("tenant") == refund["brand"]
                 and found[0].get("order_id") == refund["order_id"]
                 and found[0].get("amount_bdt") == refund["amount_bdt"])
        if not match:
            return self._human(refund, f"the payment service shows {len(found)} refund(s) "
                                       "that don't match ours")
        reference = str(found[0].get("refund_id"))
        with self.conn.transaction():
            # Proof of payment is accepted even if our lease has run out.
            row = self.conn.execute(
                "UPDATE refunds SET state = 'paid', provider_ref = %s, lease_until = NULL "
                "WHERE id = %s AND state IN ('queued', 'sending', 'needs_human') RETURNING id",
                (reference, refund["id"])).fetchone()
            if row:
                self._log(refund, "refund_paid", provider_ref=reference)

    def _human(self, refund, why):
        self._move(refund, "needs_human", "needs_human", detail={"why": why})

    def _later(self, refund, state, event, detail, also="attempts = attempts"):
        tries = refund["attempts"] + refund["failed_checks"]
        delay = min(self.retry_seconds * 2 ** tries, 30)
        self._move(refund, state, event,
                   f"{also}, lease_until = NULL, "
                   f"next_try_at = clock_timestamp() + {delay:f} * interval '1 second'",
                   detail={"answer": detail})

    def _move(self, refund, state, event, also="attempts = attempts", only_if="", params=(),
              detail=None) -> bool:
        """Changes the state if we still hold the refund. `also` is never user input."""
        with self.conn.transaction():
            row = self.conn.execute(
                f"UPDATE refunds SET state = %s, {also} WHERE id = %s AND lease_token = %s "
                f"AND state IN ('queued', 'sending') {only_if} RETURNING id",
                (state, refund["id"], refund["lease_token"], *params)).fetchone()
            if row:
                self._log(refund, event, **(detail or {}))
            return row is not None

    def _log(self, refund, event, **detail):
        audit(self.conn, actor="worker", event=event, brand=refund["brand"],
              order_id=refund["order_id"], attempt=refund["attempts"], **detail)


def main():
    logging.basicConfig(level=logging.INFO)
    url = os.environ.get("PAYMENTS_URL", "http://127.0.0.1:9000")
    timeout = float(os.environ.get("PAYMENTS_TIMEOUT", "4"))
    lease = float(os.environ.get("LEASE_SECONDS", "20"))
    retry = float(os.environ.get("RETRY_SECONDS", "1"))
    if lease < timeout * 4:
        raise SystemExit("LEASE_SECONDS must be at least 4 times PAYMENTS_TIMEOUT")
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())

    def loop():
        while not stop.is_set():
            try:
                with db.connect(autocommit=True) as conn:
                    worker = Worker(conn, Payments(url, timeout), lease_seconds=lease,
                                    retry_seconds=retry)
                    while not stop.is_set():
                        if not worker.run_once():
                            stop.wait(0.5)
            except Exception:
                log.exception("worker problem, reconnecting")
                stop.wait(2)

    with db.connect(autocommit=True) as conn:
        db.create_tables(conn)
    threads = [threading.Thread(target=loop) for _ in range(int(os.environ.get("WORKERS", "4")))]
    for thread in threads:
        thread.start()
    log.info("worker started")
    for thread in threads:
        thread.join()


if __name__ == "__main__":
    main()
