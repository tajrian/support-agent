"""Saves each message once and handles it once, in the order the customer sent it."""
import re
from dataclasses import dataclass

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.db import find_order, list_orders
from app.refunds import open_case, open_refund

# An older message that is itself stuck may hold up newer ones only this long.
STUCK_SECONDS = 30


class EventConflict(Exception):
    """An event id came back with different content."""


@dataclass(frozen=True)
class Note:
    """What the customer seems to want. Never trusted for who they are."""
    intent: str
    order_id: str | None


# Stand-in for the AI. Order matters: "don't cancel, change the address" is an
# address change.
INTENTS = (
    ("human", r"\bhuman\b|\bagent\b|\bmanush\b|মানুষ"),
    ("address_change", r"\baddress\b|\bthikana\b|ঠিকানা"),
    ("cancel", r"\bcancel\b|\bbatil\b|বাতিল"),
    ("refund", r"\brefund\b|\bferot\b|\breturn\b|ফেরত"),
    ("status", r"\bstatus\b|\bwhere\b|\bkobe\b|\bkothay\b|কবে|কোথায়"),
)


def understand(text: str) -> Note:
    order = re.search(r"\bORD-\d{1,12}\b", text, re.IGNORECASE)
    intent = next((name for name, words in INTENTS if re.search(words, text, re.IGNORECASE)),
                  "unknown")
    return Note(intent, order[0].upper() if order else None)


def save_message(conn, *, brand, event_id, phone, seq, sent_at, text) -> tuple[int, bool]:
    """Returns the message's id and whether we had already received it."""
    row = conn.execute(
        "INSERT INTO messages (brand, event_id, phone, seq, sent_at, body) "
        "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (brand, event_id) DO NOTHING RETURNING id",
        (brand, event_id, phone, seq, sent_at, text)).fetchone()
    if row:
        return row[0], False
    old_id, *old = conn.execute(
        "SELECT id, phone, seq, body FROM messages WHERE brand = %s AND event_id = %s",
        (brand, event_id)).fetchone()
    if old != [phone, seq, text]:
        # Returning the saved reply here could show it to a different customer.
        raise EventConflict
    return old_id, True


def handle(conn, message_id: int, wait_seconds: float) -> dict | None:
    """Handles a saved message, or returns None if an earlier one is still missing.

    Handling twice returns the first result. The reply and anything it changes
    are saved together, so a crash leaves either all of it or none.
    """
    with conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        who = cur.execute("SELECT brand, phone FROM messages WHERE id = %s",
                          (message_id,)).fetchone()
        # One message at a time per customer, across all copies of the service.
        cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    (f"{who['brand']} {who['phone']}",))
        message = cur.execute(
            "SELECT *, received_at + %s * interval '1 second' <= clock_timestamp() AS waited "
            "FROM messages WHERE id = %s", (wait_seconds, message_id)).fetchone()
        if message["handled_at"]:
            return {"reply": message["reply"], "action": message["action"]}

        state = cur.execute(
            "SELECT max(seq) FILTER (WHERE handled_at IS NOT NULL) AS latest, "
            "  count(*) FILTER (WHERE handled_at IS NULL AND seq < %(seq)s AND received_at "
            "    > clock_timestamp() - %(stuck)s * interval '1 second') AS earlier "
            "FROM messages WHERE brand = %(brand)s AND phone = %(phone)s",
            {**who, "seq": message["seq"], "stuck": STUCK_SECONDS}).fetchone()
        latest = state["latest"] or 0
        if message["seq"] > latest + 1 and (not message["waited"] or state["earlier"]):
            return None

        reply, action = answer(conn, who["brand"], who["phone"], understand(message["body"]),
                               message["body"])
        # Something newer was already handled, so this must not override it.
        action["late"] = message["seq"] < latest
        cur.execute("UPDATE messages SET handled_at = clock_timestamp(), reply = %s, action = %s "
                    "WHERE id = %s", (reply, Jsonb(action), message_id))
        return {"reply": reply, "action": action}


# What a person will need to decide a claim, so the customer is asked only once.
PROOF = {
    "aurora": "the delivery date, a photo if the item is damaged, and whether it is unworn "
              "with its tags",
    "bytekart": "the delivery date, and whether the box is still sealed or the item did not "
                "work on arrival",
    "greenleaf": "when it arrived, and a photo of the problem",
}


def answer(conn, brand: str, phone: str, note: Note, text: str) -> tuple[str, dict]:
    """Fixed wording for now. Cancel and address change don't do anything yet."""
    if note.intent == "human":
        open_case(conn, brand=brand, phone=phone, kind="asked_for_human")
        return ("I've passed your message to a person on our team. If you haven't already, "
                "please describe the problem in a few words so they can help faster.",
                {"type": "handover"})
    if note.intent == "refund":
        return _refund(conn, brand, phone, note, text)
    if note.intent == "status":
        return _status(conn, brand, phone, note)
    return ("We've received your message. Nothing has been changed on your orders.",
            {"type": "none", "intent": note.intent})


def _refund(conn, brand, phone, note, text):
    # "Refund everything" must never start anything, so the order has to be named.
    if not note.order_id:
        return ("Nothing has been refunded. If you want a refund, please send the order number, "
                "such as ORD-1234.", {"type": "ask_order_number"})
    outcome = open_refund(conn, brand=brand, phone=phone, order_id=note.order_id, reason=text)
    action = {"type": "refund_request", "result": outcome.result, "order_id": note.order_id}
    if outcome.result == "not_found":
        # Same words whether the order is someone else's or doesn't exist. One
        # open case per phone, so guessing order numbers can't flood the staff.
        open_case(conn, brand=brand, phone=phone, kind="refund_order_not_found")
        return (f"I can't find {note.order_id} for your number, so nothing has been refunded. "
                "I've passed your request to a person on our team. Please check the order "
                "number, and if you ordered with a different phone number, tell us which one.",
                action)
    if outcome.result == "no_money_taken":
        return (f"{note.order_id} is cash on delivery and hasn't been delivered, so no money "
                "was taken and there is nothing to refund.", action)
    if outcome.result == "human":
        open_case(conn, brand=brand, phone=phone, order_id=note.order_id,
                  kind="refund_without_valid_total")
        return (f"I've passed your refund request for {note.order_id} to our team. "
                "Nothing has been refunded yet.", action)
    action["state"] = outcome.state
    return _refund_state(conn, brand, note.order_id), action


def _refund_state(conn, brand, order_id) -> str | None:
    """What to tell the customer. Call only after checking that the order is theirs."""
    row = conn.execute(
        "SELECT state, amount_bdt, provider_ref, decision_note FROM refunds "
        "WHERE brand = %s AND order_id = %s", (brand, order_id)).fetchone()
    if not row:
        return None
    state, amount, reference, why = row
    if state == "paid":
        return (f"Your refund of BDT {amount:,} for {order_id} is done."
                + (f" Reference: {reference}." if reference else ""))
    return {
        "awaiting_decision": f"Your refund request for {order_id} is with our team. A person "
                             "will check it, and nothing has been refunded yet. To help them "
                             f"decide quickly, please send {PROOF[brand]}.",
        "queued": f"Your refund for {order_id} is being processed. You don't need to ask again.",
        "sending": f"Your refund for {order_id} is being processed. You don't need to ask again.",
        "needs_human": f"Your refund for {order_id} is being processed and our team is checking "
                       "it. You don't need to ask again.",
        "rejected": f"Your refund request for {order_id} was not approved. Reason: {why}",
        "settled_by_hand": f"Our team has settled your refund for {order_id} directly.",
    }[state]


def _status(conn, brand, phone, note):
    if note.order_id:
        order = find_order(conn, brand=brand, phone=phone, order_id=note.order_id)
        if not order:
            return (f"I can't find {note.order_id} for your number. If you ordered with a "
                    "different phone number, reply \"human\" and our team will check.",
                    {"type": "order_lookup", "found": False})
    else:
        orders = list_orders(conn, brand=brand, phone=phone)
        if not orders:
            return ("I can't find any orders for your number.",
                    {"type": "order_lookup", "found": False})
        if len(orders) > 1:
            return ("Which order do you mean? Please send the order number, such as ORD-1234.",
                    {"type": "ask_order_number"})
        order = orders[0]

    state = (f"Its status is: {order.status}." if order.status
             else "I can't confirm its status right now.")
    refund = _refund_state(conn, brand, order.order_id)
    return (f"I found your order {order.order_id} ({order.item}). {state}"
            + (f" {refund}" if refund else ""),
            {"type": "order_lookup", "found": True, "order_id": order.order_id})


def unfinished(conn, older_than_seconds: float) -> list[int]:
    """Messages saved but never handled, for example because we crashed."""
    return [row[0] for row in conn.execute(
        "SELECT id FROM messages WHERE handled_at IS NULL "
        "AND received_at < clock_timestamp() - %s * interval '1 second' "
        "ORDER BY brand, phone, seq, id LIMIT 100", (older_than_seconds,))]
