"""Decides how a refund starts, and records what people decide. Never pays."""
import hashlib
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from app.db import find_order
from app.policies import policy_on, today

APPROVAL_ABOVE_BDT = 20000


# Why an order can't be refunded, as staff are told.
BLOCKED = {
    "no_money_taken": "It is cash on delivery and was not delivered, so nothing was paid.",
    "no_total": "The order total is missing, so there is no amount to pay back.",
    "no_status": "The order's status is not known, so it can't be refunded.",
    "not_cancelled": "The order has not shipped. It must be cancelled before it is refunded.",
    "on_the_way": "The order has shipped and is not delivered, so it can't be refunded.",
}


# What we did in our records and staff must still do in the real world.
TASKS = ("order_cancelled", "address_changed")


class NotAllowed(Exception):
    """Our rules don't allow it, whoever asks."""


def refund_block(order) -> str | None:
    """The one rule for which orders can be refunded, the same for the AI and for staff.

    None means a refund is possible, not that it is due: a person may still have to approve.
    """
    if order.payment == "COD" and order.status not in ("delivered", None):
        return "no_money_taken"
    if order.total_bdt is None:
        return "no_total"
    return {None: "no_status", "placed": "not_cancelled", "packed": "not_cancelled",
            "shipped": "on_the_way"}.get(order.status)


def approval_reason(order) -> str:
    """Why a refund that is possible still waits for a person."""
    why = []
    if order.total_bdt and order.total_bdt > APPROVAL_ABOVE_BDT:
        why.append(f"It is above BDT {APPROVAL_ABOVE_BDT:,}.")
    if order.status == "delivered":
        why.append("It is a claim on a delivered order, so check the proof.")
    elif not why:
        why.append("The assistant did not cancel this order itself.")
    return " ".join(why)


@dataclass(frozen=True)
class Outcome:
    """`result` is opened, exists, not_found, or why it can't be refunded: a key of BLOCKED."""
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
                cancelled_by_us: bool = False, policy_version: int | None = None) -> Outcome:
    """Starts the only refund this order can ever have.

    `cancelled_by_us` means our code has just cancelled the order because the
    brand's policy allows it. Only that can skip approval. Call this in the same
    transaction as the cancel. `policy_version` is the one the request was judged by. If
    it isn't given, today's is recorded.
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
        if block := refund_block(order):
            return Outcome(block)  # nothing for a person to approve

        automatic = (cancelled_by_us and not order.needs_human
                     and order.payment in ("card", "bKash")
                     and order.total_bdt <= APPROVAL_ABOVE_BDT)
        state = "queued" if automatic else "awaiting_decision"
        policy_version = policy_version or policy_on(conn, brand, today()).version
        refund_id = conn.execute(
            "INSERT INTO refunds (brand, order_id, amount_bdt, reason, state, idempotency_key, "
            "decided_by, policy_version) VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (brand, order.order_id, order.total_bdt, reason, state,
             refund_key(brand, order.order_id), "rule 15" if automatic else None,
             policy_version)).fetchone()[0]
        audit(conn, actor="rules", event="refund_opened", brand=brand, order_id=order.order_id,
              state=state, amount_bdt=order.total_bdt, reason=reason, phone=order.phone,
              order_status=order.status, payment=order.payment, flags=list(order.flags),
              policy_version=policy_version)
        return Outcome("opened", refund_id, state)


def _lock_order(conn, refund_id: int, brands):
    """The refund's order, locked so it can't ship or change, and the refund's state.

    (None, None) if it isn't in one of these brands. Every change locks the order first,
    so two changes can't block each other.
    """
    row = conn.execute(
        "SELECT o.brand, o.phone, o.order_id FROM refunds r JOIN orders o USING (brand, order_id) "
        "WHERE r.id = %s AND r.brand = ANY(%s) FOR UPDATE OF o",
        (refund_id, list(brands))).fetchone()
    if not row:
        return None, None
    order = find_order(conn, brand=row[0], phone=row[1], order_id=row[2])
    return order, conn.execute("SELECT state FROM refunds WHERE id = %s",
                               (refund_id,)).fetchone()[0]


def decide(conn, refund_id: int, *, approve: bool, who: str, brands, note: str = "") -> bool:
    """Records a person's decision. False means it was already decided, or that
    the refund isn't in one of this person's brands.

    A person can only approve what the rules allow. Otherwise it raises NotAllowed."""
    if not approve and not note.strip():
        raise ValueError("a rejection needs a reason")
    with conn.transaction():
        order, state = _lock_order(conn, refund_id, brands)
        if state != "awaiting_decision":
            return False
        if approve and (block := refund_block(order)):
            raise NotAllowed(BLOCKED[block])
        return _by_person(conn, refund_id, "awaiting_decision",
                          "queued" if approve else "rejected",
                          "refund_approved" if approve else "refund_rejected", who, brands, note,
                          order_status=order.status, payment=order.payment)


def settle(conn, refund_id: int, *, was_paid: bool, who: str, brands, note: str) -> bool:
    """Closes an unclear refund after a person checked the payment records.

    There is deliberately no way to send it again from here.
    """
    if not note.strip():
        raise ValueError("say what the payment records showed")
    return _by_person(conn, refund_id, "needs_human", "paid" if was_paid else "settled_by_hand",
                      "confirmed_paid" if was_paid else "settled_by_hand", who, brands, note)


def _by_person(conn, refund_id, before, after, event, who, brands, note, **inputs) -> bool:
    if not who.strip():
        raise ValueError("a decision needs a name")
    with conn.transaction():
        # Only the first of two clicks can still match the old state.
        row = conn.execute(
            "UPDATE refunds SET state = %s, decided_by = %s, decision_note = %s, "
            "next_try_at = clock_timestamp() "
            "WHERE id = %s AND state = %s AND brand = ANY(%s) "
            "RETURNING brand, order_id, amount_bdt, policy_version",
            (after, who, note.strip() or None, refund_id, before, list(brands))).fetchone()
        if row:
            audit(conn, actor=who, event=event, brand=row[0], order_id=row[1],
                  amount_bdt=row[2], note=note.strip(), policy_version=row[3], **inputs)
        return row is not None


def open_case(conn, *, brand: str, phone: str, kind: str, order_id: str = "",
              detail: str = "") -> bool:
    """Puts something in front of a person. False means a case was already open."""
    with conn.transaction():
        opened = conn.execute(
            "INSERT INTO cases (brand, phone, order_id, kind, detail) VALUES (%s, %s, %s, %s, %s) "
            "ON CONFLICT (brand, phone, order_id, (kind = 'security_alert')) "
            "WHERE closed_at IS NULL AND kind NOT IN ('order_cancelled', 'address_changed') "
            "DO NOTHING RETURNING id",
            (brand, phone, order_id, kind, detail)).fetchone()
        if opened:
            audit(conn, actor="rules", event="case_opened", brand=brand,
                  order_id=order_id or None, case=opened[0], kind=kind, phone=phone)
        return opened is not None


def close_case(conn, case_id: int, *, who: str, brands, note: str) -> bool:
    if not who.strip() or not note.strip():
        raise ValueError("closing a case needs a name and a note")
    with conn.transaction():
        row = conn.execute(
            "UPDATE cases SET closed_at = clock_timestamp(), closed_by = %s "
            "WHERE id = %s AND closed_at IS NULL AND brand = ANY(%s) RETURNING brand, order_id",
            (who, case_id, list(brands))).fetchone()
        if row:
            audit(conn, actor=who, event="case_closed", brand=row[0], order_id=row[1] or None,
                  case=case_id, note=note.strip())
        return row is not None
