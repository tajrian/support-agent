"""Saves each message once and handles it once, in the order the customer sent it."""
import json
import re
from dataclasses import dataclass
from datetime import timedelta

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.actions import (ADDRESS_LENGTH, Decision, cancel, change_address, read_answer,
                         refund_text)
from app.ai import daily_limit_reached
from app.db import find_order, list_orders
from app.policies import DHAKA, policy_on
from app.prompt import build_prompt, find_problems
from app.refunds import APPROVAL_ABOVE_BDT, audit, open_case, open_refund, refund_block
from app.replies import reply_language, say, status_name
from app.screen import find_dangers, plain

# An older message that is itself stuck may hold up newer ones only this long.
STUCK_SECONDS = 30
# Per customer and brand. Our own choice; the assignment gives no numbers.
ALERT_AFTER, ALERT_WINDOW = 3, timedelta(hours=1)
AI_MESSAGES, AI_WINDOW = 20, timedelta(minutes=10)


class EventConflict(Exception):
    """An event id came back with different content."""


@dataclass(frozen=True)
class Note:
    """What the customer seems to want. Never trusted for who they are."""
    intent: str
    order_id: str | None


@dataclass(frozen=True)
class AskAI:
    """Nothing is done yet. Ask the AI with no database connection held, then call
    handle() again with its raw answer in `reply`, or None if the AI failed."""
    prompt: dict
    reply: str | None = None
    model: str | None = None  # which AI wrote it


# Used when no AI is connected or none answers, and for messages that must not reach the AI.
# It never cancels or changes anything, because single words are easy to misread.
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
    it first does nothing and returns an AskAI for the caller to fill in.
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

        # The policy on the day they wrote, also if we handle it later.
        policy = policy_on(conn, who["brand"], message["sent_at"].astimezone(DHAKA).date())
        late = message["seq"] < latest  # must not override what is newer
        dangers = find_dangers(message["body"])
        prompt, before = _prepare(conn, message)
        if use_ai and not dangers:
            if asked:
                reply, action = _finish(conn, message, asked, prompt, before, late, policy)
            elif _too_many(conn, message):
                reply, action = _without_ai(conn, message, prompt["reply_language"],
                                            "too_many_messages")
            elif daily_limit_reached(conn):
                reply, action = _without_ai(conn, message, prompt["reply_language"],
                                            "daily_limit")
            else:
                return AskAI(prompt)
            if asked and asked.model:
                action["ai_model"] = asked.model
        else:
            reply, action = answer(conn, who["brand"], who["phone"], understand(message["body"]),
                                   message["body"], policy)
            action["written_by"] = "fixed"
        if dangers:
            # The AI never sees this message. A real request inside it was still handled
            # above by the normal rules, and then keeps its own reply.
            action["dangers"] = dangers
            if action["type"] in ("none", "ask_order_number"):
                reply = say(reply_language(conn, **who, text=message["body"]), "own_orders_only")
            _log_danger(conn, message, dangers)
        action |= {"late": late, "policy_version": policy.version}
        cur.execute("UPDATE messages SET handled_at = clock_timestamp(), reply = %s, action = %s, "
                    "inputs = %s WHERE id = %s",
                    (reply, Jsonb(action), Jsonb(_inputs(prompt, asked)), message_id))
        return {"reply": reply, "action": action}


def _inputs(prompt, asked) -> dict:
    """What the decision was based on. For the AI, exactly what it was given and what it said."""
    facts = json.loads((asked.prompt if asked else prompt)["user"])
    del facts["customer_message"]  # already saved with the message
    if asked and asked.reply is not None:
        facts["ai_answer"] = str(asked.reply)[:4000].replace("\x00", "")
    return facts


def _prepare(conn, message) -> tuple[dict, dict | None]:
    """The prompt, and this customer's last handled message if it is safe to show the AI."""
    who = {"brand": message["brand"], "phone": message["phone"]}
    with conn.cursor(row_factory=dict_row) as cur:
        before = cur.execute(
            "SELECT body, reply, action FROM messages WHERE brand = %(brand)s "
            "AND phone = %(phone)s AND handled_at IS NOT NULL "
            "ORDER BY handled_at DESC, id DESC LIMIT 1", who).fetchone()
    if before and "dangers" in before["action"]:
        before = None
    waiting, speak = None, message["body"]
    if before and before["action"]["type"] == "confirm":
        asked = before["action"]
        waiting = {"action": asked["confirm"], "order_id": asked["order_id"],
                   "address": asked.get("address")}
        if len(speak.split()) <= 2:
            speak = before["body"]  # a bare "yes" or "ha" doesn't show the language
    prompt = build_prompt(
        conn, **who, text=message["body"], sent_on=message["sent_at"].astimezone(DHAKA).date(),
        lang=reply_language(conn, **who, text=speak), waiting=waiting,
        previous=before and {"customer": before["body"], "our_reply": before["reply"]})
    return prompt, before


def _finish(conn, message, asked, prompt, before, late, policy) -> tuple[str, dict]:
    """Does what the AI asked for, if our rules allow it. The AI only words general answers."""
    lang = prompt["reply_language"]
    decision = read_answer(asked.reply) if asked.reply is not None else None
    if not decision:
        return _without_ai(conn, message, lang,
                           "ai_failed" if asked.reply is None else "bad_answer")
    if decision.action != "none":
        # What we did is always told in our own fixed words, so it can't be told wrongly.
        reply, action = _run(conn, message, decision, before, lang, late, policy)
        return reply, action | {"chosen_by": "ai", "written_by": "fixed"}
    problems = find_problems(decision.reply, asked.prompt)
    if asked.prompt != prompt:
        problems.append("facts_changed")  # while the AI was writing
    if problems:
        return _to_person(conn, message, lang, problems)
    return decision.reply.strip(), {"type": "none", "reason": None, "chosen_by": "ai",
                                    "written_by": "ai"}


def _without_ai(conn, message, lang, problem) -> tuple[str, dict]:
    """A question about one named order needs no AI. A person gets everything else."""
    note = understand(message["body"])
    if note.intent == "status" and note.order_id:
        reply, action = _status(conn, message["brand"], message["phone"], note, lang)
        return reply, action | {"written_by": "fixed", "ai_problems": [problem]}
    return _to_person(conn, message, lang, [problem])


def _to_person(conn, message, lang, problems) -> tuple[str, dict]:
    """We have no usable answer, so we don't guess what the customer wants."""
    open_case(conn, brand=message["brand"], phone=message["phone"], kind="assistant_could_not_answer")
    return say(lang, "handover"), {
        "type": "handover", "reason": "The assistant could not answer this message.",
        "written_by": "fixed", "ai_problems": problems}


def _run(conn, message, decision: Decision, before, lang, late, policy) -> tuple[str, dict]:
    brand, phone, text = message["brand"], message["phone"], message["body"]
    who = {"brand": brand, "phone": phone}
    if decision.action == "handover":
        open_case(conn, **who, kind="needs_a_person")
        return say(lang, "handover"), {"type": "handover",
                                       "reason": "The customer needs a person."}
    if decision.action == "unclear":
        # Ask only once, so nobody is stuck in a loop of questions.
        if before and before["action"]["type"] in ("ask_details", "handover"):
            open_case(conn, **who, kind="message_unclear")
            return say(lang, "handover"), {"type": "handover",
                                           "reason": "The message is still unclear."}
        return say(lang, "ask_details"), {"type": "ask_details",
                                          "reason": "It is not clear what the customer wants."}
    if decision.action == "lookup":
        return _status(conn, brand, phone, Note("status", decision.order_id), lang)

    # The customer's own words, so the AI can't invent an order number or an address.
    said = text + (f"\n{before['body']}\n{before['reply']}" if before else "")
    if decision.action == "refund_request":
        numbers = {n.lstrip("0") for n in re.findall(r"\d+", plain(said))}
        named = decision.order_id and decision.order_id[4:].lstrip("0") in numbers
        return _refund(conn, brand, phone, Note("refund", decision.order_id if named else None),
                       text, lang, policy, late=late, can_cancel=True)

    waiting = before["action"] if before and before["action"]["type"] == "confirm" else {}
    if waiting.get("confirm") != decision.action:
        waiting = {}
    order_id = decision.order_id or waiting.get("order_id")
    if not order_id:
        orders = list_orders(conn, **who)
        if not orders:
            return say(lang, "no_orders"), {
                "type": decision.action, "result": "not_found",
                "reason": "No order was found for the customer's phone number."}
        if len(orders) > 1:
            return say(lang, "which_order"), {
                "type": "ask_order_number", "reason": "The customer has more than one order."}
        order_id = orders[0].order_id
    same_order = waiting.get("order_id") == order_id
    if decision.action == "cancel":
        return cancel(conn, **who, order_id=order_id, text=text, lang=lang, late=late,
                      confirmed=same_order, policy=policy)
    address = decision.address
    if address and address != waiting.get("address") and not (
            len(address) in ADDRESS_LENGTH and _words(address) in _words(said)):
        address = None
    if same_order and not address and not decision.address:
        address = waiting["address"]
    return change_address(conn, **who, order_id=order_id, address=address, lang=lang, late=late,
                          confirmed=same_order and address == waiting["address"], policy=policy)


def _words(text: str) -> str:
    return f" {' '.join(re.findall(r'[^\W_]+', plain(text)))} "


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
    """Stops one customer from using up the AI."""
    return conn.execute(
        "SELECT count(*) FROM messages WHERE brand = %s AND phone = %s AND id <= %s "
        "AND received_at > %s", (message["brand"], message["phone"], message["id"],
                                 message["received_at"] - AI_WINDOW)).fetchone()[0] > AI_MESSAGES


def answer(conn, brand: str, phone: str, note: Note, text: str, policy) -> tuple[str, dict]:
    """What our code did or found, in fixed words, with the reason in the action.

    Works without the AI, so it doesn't cancel orders or change addresses.
    """
    lang = reply_language(conn, brand=brand, phone=phone, text=text)
    if note.intent == "human":
        open_case(conn, brand=brand, phone=phone, kind="asked_for_human")
        return say(lang, "handover"), {"type": "handover",
                                       "reason": "The customer asked for a person."}
    if note.intent == "refund":
        return _refund(conn, brand, phone, note, text, lang, policy)
    if note.intent == "status":
        return _status(conn, brand, phone, note, lang)
    reason = ("The AI must read the message before an order can be changed."
              if note.intent in ("cancel", "address_change") else None)
    return say(lang, "received"), {"type": "none", "intent": note.intent, "reason": reason}


REASON = {
    # The same whether the order is someone else's or doesn't exist.
    "not_found": "No order with this number was found for the customer's phone number.",
    "no_money_taken": "It is cash on delivery and was not delivered, so nothing was paid.",
    "on_the_way": "It has shipped and is not delivered yet, so it can't be refunded.",
    "not_cancelled": "It has not shipped, so it must be cancelled before a refund.",
    "no_status": "The order's status is missing from our records, so a person must check it.",
    "no_total": "The order total is missing from our records, so a person must check it.",
}


def _refund(conn, brand, phone, note, text, lang, policy, *, late=False, can_cancel=False):
    """`can_cancel` is set only when the AI has read the message, since a yes is needed."""
    # "Refund everything" must never start anything, so the order has to be named.
    if not note.order_id:
        return say(lang, "refund_which_order"), {
            "type": "ask_order_number",
            "reason": "A refund is only looked at for one named order, and none was named."}
    order = find_order(conn, brand=brand, phone=phone, order_id=note.order_id)
    if can_cancel and order and refund_block(order) == "not_cancelled":
        # Money goes back only for a cancelled order, so ask about the cancel first.
        return cancel(conn, brand=brand, phone=phone, order_id=order.order_id, text=text,
                      lang=lang, late=late, confirmed=False, policy=policy, for_refund=True)
    outcome = open_refund(conn, brand=brand, phone=phone, order_id=note.order_id, reason=text,
                          policy_version=policy.version)
    action = {"type": "refund_request", "result": outcome.result, "order_id": note.order_id,
              "reason": REASON.get(outcome.result)}
    if outcome.result == "not_found":
        # Same words whether the order is someone else's or doesn't exist. One
        # open case per phone, so guessing order numbers can't flood the staff.
        open_case(conn, brand=brand, phone=phone, kind="refund_order_not_found")
        return say(lang, "refund_not_found", order_id=note.order_id), action
    if outcome.result == "no_money_taken":
        return say(lang, "refund_no_money_taken", order_id=note.order_id), action
    if outcome.result == "on_the_way":
        return say(lang, "refund_on_the_way", order_id=note.order_id), action
    if outcome.result in ("no_total", "no_status", "not_cancelled"):
        # A person looks at the situation. There is nothing to approve yet.
        open_case(conn, brand=brand, phone=phone, order_id=note.order_id,
                  kind="refund_without_valid_total" if outcome.result == "no_total"
                  else "refund_request")
        return say(lang, "refund_to_team", order_id=note.order_id), action
    action["state"] = outcome.state
    if outcome.state == "awaiting_decision":
        action["reason"] = "A person must check the claim before any money is paid back."
        if order.total_bdt > APPROVAL_ABOVE_BDT:
            action["reason"] += (f" The order total is BDT {order.total_bdt:,}, and every refund "
                                 f"above BDT {APPROVAL_ABOVE_BDT:,} needs a person's approval.")
    return refund_text(conn, brand, note.order_id, lang), action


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
    refund = refund_text(conn, brand, order.order_id, lang)
    return reply + (f" {refund}" if refund else ""), action


def unfinished(conn, older_than_seconds: float) -> list[int]:
    """Messages saved but never handled, for example because we crashed."""
    return [row[0] for row in conn.execute(
        "SELECT id FROM messages WHERE handled_at IS NULL "
        "AND received_at < clock_timestamp() - %s * interval '1 second' "
        "ORDER BY brand, phone, seq, id LIMIT 100", (older_than_seconds,))]
