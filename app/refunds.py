"""Decides how a refund starts, and records who approved it. Never pays."""
import hashlib
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from app.db import find_order

APPROVAL_ABOVE_BDT = 2000


@dataclass(frozen=True)
class Outcome:
    """`result` is one of: opened, exists, not_found, no_money_taken, human."""
    result: str
    refund_id: int | None = None
    state: str | None = None


def audit(conn, *, actor, event, brand, order_id=None, **detail) -> None:
    conn.execute("INSERT INTO audit_log (actor, event, brand, order_id, detail) "
                 "VALUES (%s, %s, %s, %s, %s)", (actor, event, brand, order_id, Jsonb(detail)))


def refund_key(brand: str, order_id: str) -> str:
    """Always the same for an order, so every attempt carries the same key."""
    return "refund-" + hashlib.sha256(f"{brand}\n{order_id}".encode()).hexdigest()[:40]


def open_refund(conn, *, brand: str, phone: str, order_id: str, reason: str,
                cancelled_by_us: bool = False) -> Outcome:
    """Starts the only refund this order can ever have.

    `cancelled_by_us` means our code has just cancelled the order because the
    brand's policy allows it. Only that can skip approval. Call this in the same
    transaction as the cancel.
    """
    with conn.transaction():
        # Lock the order, so a cancel and a refund can't pass each other.
        conn.execute("SELECT 1 FROM orders WHERE brand = %s AND order_id = %s FOR UPDATE",
                     (brand, order_id.strip().upper()))
        order = find_order(conn, brand=brand, phone=phone, order_id=order_id)
        if not order:
            return Outcome("not_found")
        if cancelled_by_us and order.status != "cancelled":
            raise ValueError("the order has not been cancelled")

        existing = conn.execute("SELECT id, state FROM refunds WHERE brand = %s AND order_id = %s",
                                (brand, order.order_id)).fetchone()
        if existing:
            return Outcome("exists", *existing)
        if order.total_bdt is None:
            return Outcome("human")  # no trustworthy amount to pay back
        if order.payment == "COD" and (cancelled_by_us or
                                       order.status in ("placed", "packed", "shipped")):
            return Outcome("no_money_taken")

        automatic = (cancelled_by_us and not order.needs_human
                     and order.payment in ("card", "bKash")
                     and order.total_bdt <= APPROVAL_ABOVE_BDT)
        state = "queued" if automatic else "awaiting_decision"
        refund_id = conn.execute(
            "INSERT INTO refunds (brand, order_id, amount_bdt, reason, state, idempotency_key, "
            "decided_by) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (brand, order.order_id, order.total_bdt, reason, state,
             refund_key(brand, order.order_id), "rule 15" if automatic else None)).fetchone()[0]
        audit(conn, actor="rules", event="refund_opened", brand=brand, order_id=order.order_id,
              state=state, amount_bdt=order.total_bdt, reason=reason,
              order_status=order.status, payment=order.payment, flags=list(order.flags))
        return Outcome("opened", refund_id, state)


def decide(conn, refund_id: int, *, approve: bool, who: str) -> bool:
    """Records a person's decision. False means it was already decided."""
    if not who.strip():
        raise ValueError("a decision needs a name")
    state = "queued" if approve else "rejected"
    with conn.transaction():
        # Only the first of two clicks can still match awaiting_decision.
        row = conn.execute(
            "UPDATE refunds SET state = %s, decided_by = %s, next_try_at = clock_timestamp() "
            "WHERE id = %s AND state = 'awaiting_decision' RETURNING brand, order_id, amount_bdt",
            (state, who, refund_id)).fetchone()
        if row:
            audit(conn, actor=who, event="refund_approved" if approve else "refund_rejected",
                  brand=row[0], order_id=row[1], amount_bdt=row[2])
        return row is not None
