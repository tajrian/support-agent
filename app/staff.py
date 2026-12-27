"""Pages where a person approves refunds and settles unclear ones."""
import json
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from psycopg.rows import dict_row

from app import actions, policies, refunds
from app.db import find_order
from app.orders import BRANDS
from app.policies import DHAKA

EVENTS = {
    "refund_opened": "Refund request opened",
    "refund_approved": "Approved",
    "refund_rejected": "Rejected",
    "order_cancelled": "Order cancelled",
    "address_changed": "The assistant changed the address",
    "sending": "Sending to the payment service",
    "attempt_failed": "The payment service refused. Nothing was paid by this try",
    "answer_accepted": "The payment service said it paid",
    "answer_unclear": "No clear answer. It may have been paid",
    "check_failed": "Could not ask the payment service",
    "found_unfinished": "Found unfinished, probably after a crash",
    "needs_human": "Handed to a person",
    "refund_paid": "Payment confirmed",
    "confirmed_paid": "A person confirmed it was paid",
    "settled_by_hand": "A person settled it by hand",
}
FLAGS = {"no_status": "The order has no status.", "bad_total": "The order total is not valid.",
         "bad_date": "The order date is not valid.", "bad_qty": "The quantity is not valid.",
         "bad_payment": "The payment method is not known."}
AI_PROBLEMS = {
    "ai_failed": "no AI answered in time", "bad_answer": "the AI's answer made no sense",
    "too_many_messages": "this customer sent too many messages",
    "daily_limit": "the daily AI spending limit was reached",
    "facts_changed": "the order changed while the AI was writing",
    "phone_number": "its answer had a phone number in it",
    "unknown_order": "it named an order that isn't this customer's",
    "our_instructions": "it repeated our instructions",
    "false_claim": "it said something was done that was not",
    "wrong_script": "it answered in the wrong language", "empty": "it wrote nothing",
}
NOTICES = {"done": "Saved.", "already": "No change: someone had already handled this.",
           "stale": "Not saved: someone added a version while you were writing. Check it first.",
           "blocked": "Nothing was changed: our rules don't allow this for the order as it is now."}

# Autoescape matters: these pages show text that customers typed.
pages = Environment(loader=FileSystemLoader(Path(__file__).with_name("templates")),
                    autoescape=True, undefined=StrictUndefined)
pages.filters["when"] = lambda t: t.astimezone(DHAKA).strftime("%d %b %Y, %I:%M:%S %p")
pages.filters["did"] = lambda kind: "general reply" if kind == "none" else kind.replace("_", " ")
pages.filters["event"] = lambda name: EVENTS.get(name, name.replace("_", " "))


def decided_by(action: dict) -> str:
    """Who or what decided a reply, in plain words."""
    if action.get("dangers"):
        return "Our rules. The message looked like a trick, so no AI saw it."
    if action.get("ai_problems"):
        why = ", ".join(AI_PROBLEMS.get(p, p.replace("_", " ")) for p in action["ai_problems"])
        return f"Our rules. No AI answer was used, because {why}."
    if action.get("chosen_by") != "ai":
        return "Our rules, without an AI."
    ai = action.get("ai_model", "The AI")
    if action["written_by"] == "ai":
        return f"{ai} wrote the reply, and our checks found no problem."
    return f"{ai} understood the message. Our rules decided what happens and wrote the reply."


class WrongLogins:
    """After 10 wrong logins in 10 minutes, an address must wait. Counted per address and not per
    name, so nobody can lock a colleague out. Kept in memory: a restart starts again."""
    LIMIT, SECONDS = 10, 600

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock, self.wrong = clock, threading.Lock(), {}

    def blocked(self, address: str) -> bool:
        with self.lock:
            since = self.clock() - self.SECONDS
            return sum(t > since for t in self.wrong.get(address, ())) >= self.LIMIT

    def add(self, address: str) -> None:
        with self.lock:
            now = self.clock()
            self.wrong = {a: times for a, times in self.wrong.items()
                          if times[-1] > now - self.SECONDS}
            self.wrong[address] = [*self.wrong.get(address, ()), now][-self.LIMIT:]


def address_of(request: Request) -> str:
    # Caddy, in front of the live site, writes the real address last.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    return forwarded or (request.client.host if request.client else "")


@dataclass(frozen=True)
class Person:
    name: str
    password: str
    brands: tuple[str, ...]


def read_users(raw: str) -> list[Person]:
    """Reads STAFF_USERS. A mistake stops the service from starting."""
    people = [Person(u["name"].strip(), u["password"], tuple(u["brands"]))
              for u in json.loads(raw or "[]")]
    for person in people:
        if not person.name or len(person.password) < 12:
            raise ValueError("every staff user needs a name and a password of 12+ characters")
        if not person.brands or not set(person.brands) <= BRANDS:
            raise ValueError(f"unknown or missing brands for {person.name}")
    if len({p.name for p in people}) != len(people):
        raise ValueError("staff names must be different, because decisions record them")
    return people


def create_router(on_database, people: list[Person]) -> APIRouter:
    basic = HTTPBasic(realm="Support staff")
    wrong_logins = WrongLogins()

    def signed_in(request: Request,
                  given: Annotated[HTTPBasicCredentials, Depends(basic)]) -> Person:
        address = address_of(request)
        if wrong_logins.blocked(address):
            raise HTTPException(429, "Too many wrong logins. Please wait 10 minutes.")
        found = None
        for person in people:  # always look at everyone, so timing tells nothing
            name_ok = secrets.compare_digest(given.username.encode(), person.name.encode())
            password_ok = secrets.compare_digest(given.password.encode(),
                                                 person.password.encode())
            if name_ok and password_ok:
                found = person
        if not found:
            wrong_logins.add(address)
            raise HTTPException(401, "Wrong name or password",
                                {"WWW-Authenticate": 'Basic realm="Support staff"'})
        # Browsers send the login by themselves, so a click must come from our page.
        origin = request.headers.get("origin")
        if request.method == "POST" and origin is not None \
                and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(403, "This request came from another site")
        return found

    router = APIRouter(prefix="/staff", include_in_schema=False)
    User = Annotated[Person, Depends(signed_in)]
    Note = Annotated[str, Form(max_length=1000)]

    def page(name, **values):
        return HTMLResponse(pages.get_template(name).render(**values), headers={
            "Cache-Control": "no-store", "Referrer-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                                       "form-action 'self'; frame-ancestors 'none'; "
                                       "base-uri 'none'"})

    def rows(sql, *params):
        def read(conn):
            with conn.cursor(row_factory=dict_row) as cur:
                return cur.execute(sql, params).fetchall()
        return on_database(read)

    def change(work, *args, back, **kwargs):
        if "\x00" in kwargs.get("note", ""):
            raise HTTPException(422, "The note contains a character that can't be saved")
        try:
            done = on_database(work, *args, **kwargs)
        except refunds.NotAllowed:
            return RedirectResponse(f"{back}?result=blocked", 303)
        except ValueError as error:
            raise HTTPException(422, str(error))
        return RedirectResponse(f"{back}?result={'done' if done else 'already'}", 303)

    @router.get("")
    def home(user: User, result: str = ""):
        brands = list(user.brands)
        refund_rows = rows(
            "SELECT r.*, o.phone, o.item, o.order_date, o.date_as_written, o.status "
            "FROM refunds r JOIN orders o USING (brand, order_id) "
            "WHERE r.brand = ANY(%s) AND r.state IN "
            "('awaiting_decision', 'needs_human', 'queued', 'sending') "
            "ORDER BY r.created_at LIMIT 500", brands)
        closed = rows(
            "SELECT r.*, o.item FROM refunds r JOIN orders o USING (brand, order_id) "
            "WHERE r.brand = ANY(%s) AND r.state IN ('paid', 'rejected', 'settled_by_hand') "
            "ORDER BY r.id DESC LIMIT 20", brands)
        cases = rows("SELECT * FROM cases WHERE brand = ANY(%s) AND closed_at IS NULL "
                     "ORDER BY kind = 'security_alert' DESC, created_at LIMIT 500", brands)
        in_force = {b: on_database(policies.policy_on, b, policies.today()) for b in brands}
        for case in cases:
            case["messages"] = messages_of(case["brand"], case["phone"], 3)
            order = case["order"] = order_of(case) if case["order_id"] else None
            is_request = order and case["kind"] not in refunds.TASKS
            case["can_cancel"] = is_request and not actions.staff_cancel_block(
                order, in_force[case["brand"]])
            case["no_refund"] = is_request and refunds.BLOCKED.get(refunds.refund_block(order))
        for refund in refund_rows:
            refund["why"] = refunds.approval_reason(order_of(refund))
        approvals = [r for r in refund_rows if r["state"] == "awaiting_decision"]
        return page("home.html", user=user, notice=NOTICES.get(result), cases=cases,
                    approvals=approvals, groups=[
            ("Check the payment records", [r for r in refund_rows if r["state"] == "needs_human"]),
            ("Being paid", [r for r in refund_rows if r["state"] in ("queued", "sending")]),
            ("Last 20 closed", closed)])

    def order_of(row):
        return on_database(find_order, brand=row["brand"], phone=row["phone"],
                           order_id=row["order_id"])

    def messages_of(brand, phone, limit):
        return rows("SELECT id, sent_at, body, reply FROM messages WHERE brand = %s AND phone = %s "
                    "ORDER BY id DESC LIMIT %s", brand, phone, limit)

    @router.get("/messages")
    def message_list(user: User):
        return page("messages.html", user=user, notice=None, messages=rows(
            "SELECT id, brand, phone, body, reply, action, received_at FROM messages "
            "WHERE brand = ANY(%s) ORDER BY id DESC LIMIT 50", list(user.brands)))

    @router.get("/messages/{message_id}")
    def message_page(message_id: int, user: User):
        found = rows("SELECT * FROM messages WHERE id = %s AND brand = ANY(%s)",
                     message_id, list(user.brands))
        if not found:
            raise HTTPException(404, "Message not found")
        message = found[0]
        action = message["action"] or {}
        refund = rows(
            "SELECT r.id, r.order_id FROM refunds r JOIN orders o USING (brand, order_id) "
            "WHERE r.brand = %s AND r.order_id = %s AND o.phone = %s",
            message["brand"], action.get("order_id"), message["phone"])
        return page("message.html", user=user, notice=None, m=message, action=action,
                    decided=decided_by(action) if action else None, refund=refund,
                    calls=rows("SELECT * FROM ai_calls WHERE message_id = %s ORDER BY id",
                               message_id))

    @router.get("/refunds/{refund_id}")
    def refund_page(refund_id: int, user: User, result: str = ""):
        found = rows(
            "SELECT r.*, o.phone, o.item, o.qty, o.order_date, o.date_as_written, o.status, o.payment, o.flags "
            "FROM refunds r JOIN orders o USING (brand, order_id) "
            "WHERE r.id = %s AND r.brand = ANY(%s)", refund_id, list(user.brands))
        if not found:
            raise HTTPException(404, "Refund not found")
        refund = found[0]
        warnings = [FLAGS.get(flag, flag) for flag in refund["flags"]]
        if refund["status"] == "cancelled" and refund["state"] == "awaiting_decision":
            warnings.append("This order is cancelled. Check that it wasn't already refunded.")
        order = order_of(refund)
        block = refunds.refund_block(order)
        history = rows("SELECT at, actor, event, detail FROM audit_log "
                       "WHERE brand = %s AND order_id = %s ORDER BY id",
                       refund["brand"], refund["order_id"])
        return page("refund.html", user=user, refund=refund, warnings=warnings, history=history,
                    messages=messages_of(refund["brand"], refund["phone"], 20),
                    notice=NOTICES.get(result), blocked=refunds.BLOCKED.get(block),
                    why=refunds.approval_reason(order))

    @router.post("/refunds/{refund_id}/decide")
    def decide(refund_id: int, user: User, choice: Annotated[str, Form()], note: Note = ""):
        if choice not in ("approve", "reject"):
            raise HTTPException(422, "choose approve or reject")
        return change(refunds.decide, refund_id, approve=choice == "approve", who=user.name,
                      brands=user.brands, note=note, back=f"/staff/refunds/{refund_id}")

    @router.post("/refunds/{refund_id}/settle")
    def settle(refund_id: int, user: User, choice: Annotated[str, Form()], note: Note = ""):
        if choice not in ("was_paid", "by_hand"):
            raise HTTPException(422, "choose was_paid or by_hand")
        return change(refunds.settle, refund_id, was_paid=choice == "was_paid", who=user.name,
                      brands=user.brands, note=note, back=f"/staff/refunds/{refund_id}")

    @router.post("/cases/{case_id}/close")
    def close(case_id: int, user: User, note: Note = ""):
        return change(refunds.close_case, case_id, who=user.name, brands=user.brands,
                      note=note, back="/staff")

    @router.post("/cases/{case_id}/cancel")
    def cancel_order(case_id: int, user: User, note: Note = ""):
        return change(actions.cancel_from_case, case_id, who=user.name, brands=user.brands,
                      note=note, back="/staff")

    @router.get("/policies")
    def policy_page(user: User, result: str = ""):
        known = {b: on_database(policies.versions, b) for b in user.brands}
        in_force = {b: on_database(policies.policy_on, b, policies.today()).version
                    for b in user.brands}
        return page("policies.html", user=user, notice=NOTICES.get(result), known=known,
                    in_force=in_force, choices=policies.CHOICES, today=policies.today())

    @router.post("/policies/{brand}")
    def add_policy(brand: str, user: User, after: Annotated[int, Form()],
                   starts_on: Annotated[date, Form()], body: Annotated[str, Form()],
                   cancel_prepaid: Annotated[str, Form()], cancel_cod: Annotated[str, Form()],
                   address_change: Annotated[str, Form()]):
        if brand not in user.brands:
            raise HTTPException(404, "Brand not found")
        try:
            done = on_database(policies.add_version, brand=brand, after=after, body=body,
                               starts_on=starts_on, who=user.name, cancel_prepaid=cancel_prepaid,
                               cancel_cod=cancel_cod, address_change=address_change)
        except ValueError as error:
            raise HTTPException(422, str(error))
        return RedirectResponse(f"/staff/policies?result={'done' if done else 'stale'}", 303)

    return router
