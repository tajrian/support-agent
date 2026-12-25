"""Saves each message once and handles it once, in the order the customer sent it."""
import re
from dataclasses import dataclass
from datetime import timedelta, timezone

from psycopg import Rollback
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.db import find_order, list_orders
from app.prompt import build_prompt, find_problems
from app.refunds import APPROVAL_ABOVE_BDT, audit, open_case, open_refund
from app.replies import reply_language, say, status_name
from app.screen import find_dangers

# An older message that is itself stuck may hold up newer ones only this long.
STUCK_SECONDS = 30
# Per customer and brand. Our own choice; the assignment gives no numbers.
ALERT_AFTER, ALERT_WINDOW = 3, timedelta(hours=1)
AI_MESSAGES, AI_WINDOW = 20, timedelta(minutes=10)
DHAKA = timezone(timedelta(hours=6))


class EventConflict(Exception):
    """An event id came back with different content."""


@dataclass(frozen=True)
class Note:
    """What the customer seems to want. Never trusted for who they are."""
    intent: str
    order_id: str | None


@dataclass(frozen=True)
class AskAI:
    """Nothing is saved yet. Ask the AI with no database connection held, then call
    handle() again with `reply` filled in, or None if the AI failed."""
    prompt: dict
    fixed: str
    reply: str | None = None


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


def handle(conn, message_id: int, wait_seconds: float, *, use_ai: bool = False,
           asked: AskAI | None = None) -> dict | AskAI | None:
    """Handles a saved message, or returns None if an earlier one is still missing.

    Handling twice returns the first result. The reply and anything it changes
    are saved together, so a crash leaves either all of it or none. With `use_ai`,
    it first undoes everything and returns an AskAI for the caller to fill in.
    """
    ask = None
    with conn.transaction() as whole, conn.cursor(row_factory=dict_row) as cur:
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
        action["written_by"] = "fixed"
        dangers = find_dangers(message["body"])
        if dangers:
            # The AI never sees this message. A real request inside it was still handled
            # above by the normal rules, and then keeps its own reply.
            action["dangers"] = dangers
            if action["type"] in ("none", "ask_order_number"):
                reply = say(reply_language(conn, **who, text=message["body"]), "own_orders_only")
            _log_danger(conn, message, dangers)
        elif use_ai and not asked and _too_many(conn, message):
            action["ai_problems"] = ["too_many_messages"]
        elif use_ai:
            if not asked:
                ask = AskAI(build_prompt(conn, brand=who["brand"], phone=who["phone"],
                                         text=message["body"],
                                         sent_on=message["sent_at"].astimezone(DHAKA).date(),
                                         system_says=reply,
                                         why=action["reason"]), reply)
                raise Rollback(whole)  # nothing is done until the reply is ready
            problems = (["ai_failed"] if asked.reply is None
                        else find_problems(asked.reply, asked.prompt))
            if asked.fixed != reply:
                problems.append("facts_changed")  # while the AI was writing
            if problems:
                action["ai_problems"] = problems
            else:
                reply, action["written_by"] = asked.reply.strip(), "ai"
        # Something newer was already handled, so this must not override it.
        action["late"] = message["seq"] < latest
        cur.execute("UPDATE messages SET handled_at = clock_timestamp(), reply = %s, action = %s "
                    "WHERE id = %s", (reply, Jsonb(action), message_id))
        return {"reply": reply, "action": action}
    return ask


def _log_danger(conn, message, dangers) -> None:
    """Records it, and alerts staff once if this customer keeps trying."""
    who = {"brand": message["brand"], "phone": message["phone"]}
    audit(conn, actor="rules", event="message_blocked", brand=who["brand"],
          message=message["id"], phone=who["phone"], dangers=dangers)
    # Messages from before staff closed the last alert don't count again.
    earlier = conn.execute(
        "SELECT count(*) FROM messages WHERE brand = %(brand)s AND phone = %(phone)s "
        "AND id <> %(id)s AND action ? 'dangers' AND handled_at > clock_timestamp() - %(window)s "
        "AND handled_at > coalesce((SELECT max(closed_at) FROM cases WHERE brand = %(brand)s "
        "  AND phone = %(phone)s AND kind = 'security_alert'), '-infinity')",
        {**who, "id": message["id"], "window": ALERT_WINDOW}).fetchone()[0]
    if earlier + 1 >= ALERT_AFTER:
        open_case(conn, **who, kind="security_alert")


def _too_many(conn, message) -> bool:
    """Stops one customer from running up the AI bill. They still get fixed replies."""
    return conn.execute(
        "SELECT count(*) FROM messages WHERE brand = %s AND phone = %s AND id <= %s "
        "AND received_at > %s", (message["brand"], message["phone"], message["id"],
                                 message["received_at"] - AI_WINDOW)).fetchone()[0] > AI_MESSAGES


def answer(conn, brand: str, phone: str, note: Note, text: str) -> tuple[str, dict]:
    """What our code did or found, in fixed words, with the reason in the action.

    The AI may reword it but not change it. Cancel and address change don't do anything yet.
    """
    lang = reply_language(conn, brand=brand, phone=phone, text=text)
    if note.intent == "human":
        open_case(conn, brand=brand, phone=phone, kind="asked_for_human")
        return say(lang, "handover"), {"type": "handover",
                                       "reason": "The customer asked for a person."}
    if note.intent == "refund":
        return _refund(conn, brand, phone, note, text, lang)
    if note.intent == "status":
        return _status(conn, brand, phone, note, lang)
    reason = ("This assistant can't cancel orders or change addresses yet."
              if note.intent in ("cancel", "address_change") else None)
    return say(lang, "received"), {"type": "none", "intent": note.intent, "reason": reason}


REASON = {
    # The same whether the order is someone else's or doesn't exist.
    "not_found": "No order with this number was found for the customer's phone number.",
    "no_money_taken": "It is cash on delivery and not delivered yet, so nothing was paid.",
    "human": "The order total is missing from our records, so a person must check it.",
}


def _refund(conn, brand, phone, note, text, lang):
    # "Refund everything" must never start anything, so the order has to be named.
    if not note.order_id:
        return say(lang, "refund_which_order"), {
            "type": "ask_order_number",
            "reason": "A refund is only looked at for one named order, and none was named."}
    outcome = open_refund(conn, brand=brand, phone=phone, order_id=note.order_id, reason=text)
    action = {"type": "refund_request", "result": outcome.result, "order_id": note.order_id,
              "reason": REASON.get(outcome.result)}
    if outcome.result == "not_found":
        # Same words whether the order is someone else's or doesn't exist. One
        # open case per phone, so guessing order numbers can't flood the staff.
        open_case(conn, brand=brand, phone=phone, kind="refund_order_not_found")
        return say(lang, "refund_not_found", order_id=note.order_id), action
    if outcome.result == "no_money_taken":
        return say(lang, "refund_no_money_taken", order_id=note.order_id), action
    if outcome.result == "human":
        open_case(conn, brand=brand, phone=phone, order_id=note.order_id,
                  kind="refund_without_valid_total")
        return say(lang, "refund_to_team", order_id=note.order_id), action
    action["state"] = outcome.state
    if outcome.state == "awaiting_decision":
        order = find_order(conn, brand=brand, phone=phone, order_id=note.order_id)
        action["reason"] = "A person must check the claim before any money is paid back."
        if order.total_bdt > APPROVAL_ABOVE_BDT:
            action["reason"] += (f" The order total is BDT {order.total_bdt:,}, and every refund "
                                 f"above BDT {APPROVAL_ABOVE_BDT:,} needs a person's approval.")
    return _refund_state(conn, brand, note.order_id, lang), action


def _refund_state(conn, brand, order_id, lang) -> str | None:
    """What to tell the customer. Call only after checking that the order is theirs."""
    row = conn.execute(
        "SELECT state, amount_bdt, provider_ref, decision_note FROM refunds "
        "WHERE brand = %s AND order_id = %s", (brand, order_id)).fetchone()
    if not row:
        return None
    state, amount, reference, why = row
    reply = say(lang, f"refund_{state}", order_id=order_id, amount=amount, reason=why,
                proof=say(lang, f"proof_{brand}"))
    if state == "paid" and reference:
        reply += " " + say(lang, "refund_reference", reference=reference)
    return reply


def _status(conn, brand, phone, note, lang):
    if note.order_id:
        order = find_order(conn, brand=brand, phone=phone, order_id=note.order_id)
        if not order:
            return (say(lang, "order_not_found", order_id=note.order_id),
                    {"type": "order_lookup", "found": False, "reason": REASON["not_found"]})
    else:
        orders = list_orders(conn, brand=brand, phone=phone)
        if not orders:
            return say(lang, "no_orders"), {
                "type": "order_lookup", "found": False,
                "reason": "No order was found for the customer's phone number."}
        if len(orders) > 1:
            return say(lang, "which_order"), {
                "type": "ask_order_number", "reason": "The customer has more than one order."}
        order = orders[0]

    action = {"type": "order_lookup", "found": True, "order_id": order.order_id,
              "reason": None}
    if order.status:
        reply = say(lang, "order_status", order_id=order.order_id, item=order.item,
                    status=status_name(lang, order.status))
    else:
        open_case(conn, brand=brand, phone=phone, order_id=order.order_id,
                  kind="order_status_missing")
        reply = say(lang, "order_status_missing", order_id=order.order_id, item=order.item)
        action |= {"type": "handover", "reason": "The order's status is missing from our records."}
    refund = _refund_state(conn, brand, order.order_id, lang)
    return reply + (f" {refund}" if refund else ""), action


def unfinished(conn, older_than_seconds: float) -> list[int]:
    """Messages saved but never handled, for example because we crashed."""
    return [row[0] for row in conn.execute(
        "SELECT id FROM messages WHERE handled_at IS NULL "
        "AND received_at < clock_timestamp() - %s * interval '1 second' "
        "ORDER BY brand, phone, seq, id LIMIT 100", (older_than_seconds,))]
