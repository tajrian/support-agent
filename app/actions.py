"""The fixed list of actions the AI may choose from, and what our code does for each.

The AI only names an action. The rules here decide whether it happens, and they run
again on the current data after the AI has answered.
"""
import json
import re
from dataclasses import dataclass

from app.db import find_order
from app.policies import BEFORE_DELIVERY, BEFORE_SHIPPING, policy_on, today
from app.refunds import (APPROVAL_ABOVE_BDT, TASKS, NotAllowed, audit, close_case,
                         open_case, open_refund, refund_block)
from app.replies import say
from app.screen import plain

ACTIONS = ("lookup", "cancel", "address_change", "refund_request", "handover", "unclear",
           "none")
ADDRESS_LENGTH = range(5, 301)

NOT_SHIPPED = ("placed", "packed")
ALLOWED, REFUSED, HUMAN = "allowed", "refused", "human"


@dataclass(frozen=True)
class Decision:
    """What the AI answered. The action is only a request until our rules allow it.
    `reply` is used only for general questions. Every action has its own fixed replies."""
    reply: str
    action: str
    order_id: str | None = None
    address: str | None = None


def read_answer(raw: str) -> Decision | None:
    """None means the answer can't be used, so a person must take over."""
    try:
        answer = json.loads(re.sub(r"^\s*```(?:json)?|```\s*$", "", raw))
    except ValueError:
        return None
    if not isinstance(answer, dict) or answer.get("action") not in ACTIONS:
        return None
    reply, order_id, address = (answer.get(k) for k in ("reply", "order_id", "address"))
    reply = reply or ""  # only used when the action is none
    if not isinstance(reply, str) or not all(
            v is None or isinstance(v, str) for v in (order_id, address)):
        return None
    number = re.fullmatch(r"\s*ord\W*(\d{1,12})\s*", plain(order_id or ""))
    return Decision(reply, answer["action"], f"ORD-{number[1]}" if number else None,
                    " ".join((address or "").split()) or None)


# The brand rules, read from its policy version. Each returns the result and the reason, which is also shown to the AI.

def cancel_rule(order, policy) -> tuple[str, str]:
    if order.status == "cancelled":
        return "already_cancelled", "The order is already cancelled."
    if order.needs_human:
        return HUMAN, "Some of the order's details are missing or not valid in our records."
    rule = policy.cancel_cod if order.payment == "COD" else policy.cancel_prepaid
    if rule == BEFORE_SHIPPING:
        if order.status in NOT_SHIPPED:
            return ALLOWED, "The order has not shipped yet."
        return REFUSED, "The order has already shipped."
    if rule == BEFORE_DELIVERY:
        if order.status == "delivered":
            return REFUSED, "The order has already been delivered."
        return ALLOWED, "The order has not been delivered yet."
    return HUMAN, "The brand's policy does not say whether this order can be cancelled."


def staff_cancel_block(order, policy) -> str | None:
    """Why staff can't cancel it. Where a brand's policy is silent, staff may decide."""
    if order.status in NOT_SHIPPED or cancel_rule(order, policy)[0] == ALLOWED:
        return None
    return {None: "The order's status is not known, so it can't be cancelled.",
            "cancelled": "The order is already cancelled."}.get(
                order.status, "The order has already shipped, so it can't be cancelled.")


def address_rule(order, policy) -> tuple[str, str]:
    if order.needs_human:
        return HUMAN, "Some of the order's details are missing or not valid in our records."
    if policy.address_change == BEFORE_SHIPPING:
        if order.status in NOT_SHIPPED:
            return ALLOWED, "The order has not shipped yet."
        if order.status == "cancelled":
            return "already_cancelled", "The order is cancelled."
        return REFUSED, "The order has already shipped."
    return HUMAN, "The brand's policy does not say whether the address can be changed."


def cancel(conn, *, brand, phone, order_id, text, lang, late, confirmed, policy,
           for_refund=False) -> tuple[str, dict]:
    """Cancels the order and starts its refund together, or says why not.

    `for_refund` means they asked for a refund of an order that has not shipped. We then
    always ask them about the cancel first, and say why."""
    action = {"type": "cancel", "order_id": order_id}
    order, stop = _start(conn, brand, phone, order_id, lang, late, action, "cancel_request")
    if stop:
        return stop
    result, reason = cancel_rule(order, policy)
    action |= {"result": result, "reason": reason}
    if result == HUMAN and (confirmed or not for_refund):
        open_case(conn, brand=brand, phone=phone, order_id=order_id, kind="cancel_request")
        return say(lang, "cancel_to_team", order_id=order_id), action
    if result == "already_cancelled":
        refund = refund_text(conn, brand, order_id, lang)
        return _join(say(lang, "already_cancelled", order_id=order_id), refund), action
    if result == REFUSED:
        refused = ("bytekart" if brand == "bytekart" else
                   "delivered" if order.status == "delivered" else "shipped")
        return say(lang, f"cancel_refused_{refused}", order_id=order_id), action
    if not confirmed:
        action |= {"type": "confirm", "confirm": "cancel", "result": "waiting_for_yes"}
        return say(lang, "refund_needs_cancel" if for_refund else "cancel_confirm",
                   order_id=order_id, item=order.item), action

    _cancel_order(conn, order, policy, actor="rules", by="the customer", reason=reason)
    refund = open_refund(conn, brand=brand, phone=phone, order_id=order_id,
                         reason=f"The customer cancelled the order: {text}", cancelled_by_us=True,
                         policy_version=policy.version)
    action |= {"result": "cancelled", "refund": refund.state or refund.result}
    after = (say(lang, "cancel_nothing_paid") if refund.result == "no_money_taken"
             else refund_text(conn, brand, order_id, lang))
    return _join(say(lang, "cancel_done", order_id=order_id), after), action


def _cancel_order(conn, order, policy, *, actor, by, reason) -> None:
    """Call only with the order locked and after checking the rules."""
    who = {"brand": order.brand, "phone": order.phone, "order_id": order.order_id}
    conn.execute("UPDATE orders SET status = 'cancelled' WHERE brand = %(brand)s "
                 "AND phone = %(phone)s AND order_id = %(order_id)s", who)
    audit(conn, actor=actor, event="order_cancelled", **who, status_before=order.status,
          payment=order.payment, reason=reason, policy_version=policy.version)
    open_case(conn, **who, kind="order_cancelled",
              detail=f"It was {order.status} when {by} cancelled it.")


def cancel_from_case(conn, case_id: int, *, who: str, brands, note: str = "") -> bool:
    """Staff cancel the order a customer's request is about. A refund, if money was paid,
    then waits for approval. False means the request was already closed."""
    with conn.transaction():
        row = conn.execute(
            "SELECT o.brand, o.phone, o.order_id FROM cases c JOIN orders o "
            "USING (brand, phone, order_id) WHERE c.id = %s AND c.brand = ANY(%s) "
            "AND c.kind <> ALL(%s) FOR UPDATE OF o", (case_id, list(brands), list(TASKS))).fetchone()
        if not row or not close_case(conn, case_id, who=who, brands=brands,
                                     note=note.strip() or "Cancelled the order"):
            return False
        customer = dict(zip(("brand", "phone", "order_id"), row))
        order = find_order(conn, **customer)
        policy = policy_on(conn, order.brand, today())
        if block := staff_cancel_block(order, policy):
            raise NotAllowed(block)
        _cancel_order(conn, order, policy, actor=who, by=who, reason="The customer asked for it.")
        refund = open_refund(conn, **customer,
                             reason=f"The customer asked to cancel. {who} cancelled the order.")
        if refund.result == "no_total":
            open_case(conn, **customer, kind="refund_without_valid_total")
        return True


def change_address(conn, *, brand, phone, order_id, address, lang, late, confirmed,
                   policy) -> tuple[str, dict]:
    """Points the order at the new address. Old address rows are kept."""
    action = {"type": "address_change", "order_id": order_id}
    order, stop = _start(conn, brand, phone, order_id, lang, late, action,
                         "address_change_request")
    if stop:
        return stop
    result, reason = address_rule(order, policy)
    action |= {"result": result, "reason": reason}
    if result == HUMAN:
        open_case(conn, brand=brand, phone=phone, order_id=order_id,
                  kind="address_change_request")
        return say(lang, "address_to_team", order_id=order_id), action
    if result == "already_cancelled":
        return say(lang, "already_cancelled", order_id=order_id), action
    if result == REFUSED:
        return say(lang, "address_refused", order_id=order_id), action
    if not address:
        action |= {"type": "ask_address", "result": "no_address"}
        return say(lang, "ask_address", order_id=order_id), action
    if not confirmed:
        action |= {"type": "confirm", "confirm": "address_change", "address": address,
                   "result": "waiting_for_yes"}
        return say(lang, "address_confirm", order_id=order_id, address=address), action

    before = conn.execute("SELECT address_id FROM orders WHERE brand = %s AND phone = %s "
                          "AND order_id = %s", (brand, phone, order_id)).fetchone()[0]
    conn.execute("INSERT INTO addresses (brand, phone, address) VALUES (%s, %s, %s) "
                 "ON CONFLICT (brand, phone, address) DO NOTHING", (brand, phone, address))
    after = conn.execute("SELECT id FROM addresses WHERE brand = %s AND phone = %s "
                         "AND address = %s", (brand, phone, address)).fetchone()[0]
    if after != before:
        conn.execute("UPDATE orders SET address_id = %s WHERE brand = %s AND phone = %s "
                     "AND order_id = %s", (after, brand, phone, order_id))
        audit(conn, actor="rules", event="address_changed", brand=brand, order_id=order_id,
              phone=phone, old_address_id=before, new_address_id=after, reason=reason,
              policy_version=policy.version)
        open_case(conn, brand=brand, phone=phone, order_id=order_id, kind="address_changed",
                  detail=f"New address: {address}")
    action |= {"result": "changed", "address_id": after}
    return say(lang, "address_done", order_id=order_id, address=address), action


def _start(conn, brand, phone, order_id, lang, late, action, kind):
    """Finds and locks the customer's order. The second value is set if we must stop."""
    # Locked, so a cancel, an address change and a refund can't pass each other.
    conn.execute("SELECT 1 FROM orders WHERE brand = %s AND phone = %s AND order_id = %s "
                 "FOR UPDATE", (brand, phone, order_id))
    order = find_order(conn, brand=brand, phone=phone, order_id=order_id)
    if not order:
        # The same whether the order is someone else's or doesn't exist.
        action |= {"result": "not_found",
                   "reason": "No order with this number was found for the customer's phone number."}
        return None, (say(lang, "order_not_found", order_id=order_id), action)
    if late:
        action |= {"result": "late", "reason": "A newer message was already handled."}
        open_case(conn, brand=brand, phone=phone, order_id=order_id, kind=kind)
        return None, (say(lang, "late_to_team", order_id=order_id), action)
    return order, None


def refund_text(conn, brand, order_id, lang) -> str | None:
    """What to tell the customer. Call only after checking that the order is theirs."""
    row = conn.execute(
        "SELECT r.state, r.amount_bdt, r.provider_ref, r.decision_note, o.status "
        "FROM refunds r JOIN orders o USING (brand, order_id) "
        "WHERE r.brand = %s AND r.order_id = %s", (brand, order_id)).fetchone()
    if not row:
        return None
    state, amount, reference, why, status = row
    if state == "awaiting_decision" and status == "cancelled":
        return say(lang, "refund_awaiting_cancelled", order_id=order_id)  # no proof needed
    reply = say(lang, f"refund_{state}", order_id=order_id, amount=amount, reason=why,
                proof=say(lang, f"proof_{brand}"))
    if state == "paid" and reference:
        reply += " " + say(lang, "refund_reference", reference=reference)
    return reply


def _join(*parts) -> str:
    return " ".join(filter(None, parts))


# What the AI is told would happen, so it can answer "can I still cancel this?" correctly.

def options(order, refund: str, policy) -> dict:
    """`refund` is the state of the order's refund in plain words, or "none"."""
    result, why = cancel_rule(order, policy)
    if_cancel = f"{_EFFECT[result]} {why}"
    if result == ALLOWED:
        if order.payment == "COD":
            if_cancel += " After the cancel there is nothing to refund, because nothing was paid."
        elif order.total_bdt <= APPROVAL_ABOVE_BDT:
            if_cancel += " After the cancel the refund starts by itself."
        else:
            if_cancel += (f" After the cancel a person must approve the refund, because it is "
                          f"above BDT {APPROVAL_ABOVE_BDT:,}.")
    result, why = address_rule(order, policy)
    if_address = f"{_EFFECT[result]} {why}"

    block = refund_block(order)
    if refund != "none":
        if_refund = f"No second refund is started. The refund is already: {refund}."
    elif block == "no_total":
        if_refund = "It goes to a person, because the total is missing. Nothing is refunded yet."
    elif block == "no_money_taken":
        if_refund = "Nothing to refund: it is cash on delivery and not delivered, so nothing was paid."
    elif block == "on_the_way":
        if_refund = ("Refused, nothing changes. It has shipped and is not delivered yet. A "
                     "refund is possible only for a claim after it is delivered.")
    elif block == "not_cancelled":
        if_refund = ("It must be cancelled first, so the customer is asked to confirm the "
                     "cancel. Nothing is refunded yet.")
    elif block == "no_status":
        if_refund = "It goes to a person, because the status is not known. Nothing is refunded yet."
    else:
        if_refund = ("It goes to a person who checks the claim. Nothing is refunded yet. "
                     + ("Nothing more is needed from the customer." if order.status == "cancelled"
                        else f"Ask for {say('en', f'proof_{order.brand}')}."))
        if order.total_bdt > APPROVAL_ABOVE_BDT:
            if_refund += f" Every refund above BDT {APPROVAL_ABOVE_BDT:,} needs a person's approval."
    return {"if_cancel": if_cancel, "if_address_change": if_address,
            "if_refund_request": if_refund}


_EFFECT = {
    ALLOWED: "Allowed, once the customer has said yes.",
    REFUSED: "Refused, nothing changes.",
    HUMAN: "It goes to a person, nothing changes yet.",
    "already_cancelled": "Nothing changes.",
}
