"""Each brand's policy, in versions with a start date.

A version holds the text the AI reads and the rules our code follows, so the two can't
change apart. Versions are only ever added. The limits that no brand can change, such as
approval above BDT 2,000, are in refunds.py.
"""
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from psycopg.errors import UniqueViolation
from psycopg.rows import class_row

DHAKA = timezone(timedelta(hours=6))
FILES = Path(__file__).resolve().parent.parent / "fde-data-pack" / "policies"

BEFORE_SHIPPING, BEFORE_DELIVERY, ASK_PERSON = "before_shipping", "before_delivery", "ask_person"
# What a brand may choose, in the words staff see.
CHOICES = {
    "cancel_prepaid": (BEFORE_SHIPPING, ASK_PERSON),
    "cancel_cod": (BEFORE_SHIPPING, BEFORE_DELIVERY, ASK_PERSON),
    "address_change": (BEFORE_SHIPPING, ASK_PERSON),
}


@dataclass(frozen=True)
class Policy:
    brand: str
    version: int
    starts_on: date
    body: str
    cancel_prepaid: str
    cancel_cod: str
    address_change: str
    added_by: str = "the client's policy file"


COLUMNS = ", ".join(f.name for f in fields(Policy))


def _first(brand, starts_on, *rules) -> Policy:
    return Policy(brand, 1, starts_on, (FILES / f"{brand}.md").read_text("utf-8").strip(), *rules)


# Version 1: the client's files, each starting on the latest date written in it. Where a
# file doesn't say, a person decides. Read at start-up, so a missing file is noticed at once.
FIRST = {p.brand: p for p in (
    _first("aurora", date(2026, 11, 15), ASK_PERSON, ASK_PERSON, ASK_PERSON),
    _first("bytekart", date(2026, 10, 10), BEFORE_SHIPPING, BEFORE_SHIPPING, BEFORE_SHIPPING),
    _first("greenleaf", date(2026, 9, 1), ASK_PERSON, BEFORE_DELIVERY, ASK_PERSON),
)}


def today() -> date:
    return datetime.now(DHAKA).date()


def _insert(conn, policy: Policy, conflict="") -> None:
    marks = ", ".join(["%s"] * len(fields(Policy)))
    conn.execute(f"INSERT INTO policies ({COLUMNS}) VALUES ({marks}) {conflict}",
                 [getattr(policy, f.name) for f in fields(Policy)])


def add_first_versions(conn) -> None:
    for policy in FIRST.values():
        _insert(conn, policy, "ON CONFLICT DO NOTHING")


def versions(conn, brand: str) -> list[Policy]:
    """Newest first."""
    with conn.cursor(row_factory=class_row(Policy)) as cur:
        return cur.execute(f"SELECT {COLUMNS} FROM policies WHERE brand = %s "
                           "ORDER BY version DESC", (brand,)).fetchall()


def policy_on(conn, brand: str, day: date) -> Policy:
    """The version in force on this day. If two start on the same day, the newer one is a
    correction and wins. Before the first version there is nothing older, so the first."""
    known = versions(conn, brand)
    started = [p for p in known if p.starts_on <= day]
    return max(started, key=lambda p: (p.starts_on, p.version)) if started else known[-1]


def add_version(conn, *, brand: str, after: int, starts_on: date, body: str, who: str,
                **rules) -> bool:
    """`after` is the newest version the person saw. False means someone added one since."""
    if starts_on < today():
        raise ValueError("a policy can't start in the past, because decisions were already made")
    if not 1 <= len(body.strip()) <= 20_000 or "\x00" in body:
        raise ValueError("the policy text is empty, too long or has a character we can't save")
    if set(rules) != set(CHOICES) or any(rules[k] not in CHOICES[k] for k in CHOICES):
        raise ValueError("choose one of the listed rules")
    newest = versions(conn, brand)[0].version
    if newest != after:
        return False
    try:
        with conn.transaction():
            _insert(conn, Policy(brand, after + 1, starts_on, body.strip().replace("\r\n", "\n"),
                                 **rules, added_by=who))
    except UniqueViolation:  # someone saved at the same moment
        return False
    return True
