"""Saves each message once and handles it once, in the order the customer sent it."""
import re
from dataclasses import dataclass

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.db import find_order, list_orders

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

        reply, action = answer(conn, who["brand"], who["phone"], understand(message["body"]))
        # Something newer was already handled, so this must not override it.
        action["late"] = message["seq"] < latest
        cur.execute("UPDATE messages SET handled_at = clock_timestamp(), reply = %s, action = %s "
                    "WHERE id = %s", (reply, Jsonb(action), message_id))
        return {"reply": reply, "action": action}


def answer(conn, brand: str, phone: str, note: Note) -> tuple[str, dict]:
    """Fixed wording for now. Only order lookup does anything yet."""
    if note.intent != "status":
        return ("We've received your message. Nothing has been changed on your orders.",
                {"type": "none", "intent": note.intent})

    if note.order_id:
        order = find_order(conn, brand=brand, phone=phone, order_id=note.order_id)
        if not order:
            return (f"I can't find {note.order_id} for your number.",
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
    return (f"I found your order {order.order_id} ({order.item}). {state}",
            {"type": "order_lookup", "found": True, "order_id": order.order_id})


def unfinished(conn, older_than_seconds: float) -> list[int]:
    """Messages saved but never handled, for example because we crashed."""
    return [row[0] for row in conn.execute(
        "SELECT id FROM messages WHERE handled_at IS NULL "
        "AND received_at < clock_timestamp() - %s * interval '1 second' "
        "ORDER BY brand, phone, seq, id LIMIT 100", (older_than_seconds,))]
