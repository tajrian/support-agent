"""Cleans the client's order export and reports every fix, rejection and doubt.

Nothing is guessed. A row whose owner can't be identified is rejected. A row
with a doubtful value is kept, but flagged so code sends any change to a human.

Run:  python3 -m app.orders fde-data-pack/orders.csv reports/order_cleaning.md
"""
import csv
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

BRANDS = {"aurora", "bytekart", "greenleaf"}
STATUSES = {"placed", "packed", "shipped", "delivered", "cancelled"}
PAYMENTS = {"card": "card", "bkash": "bKash", "cod": "COD"}
# Slash dates are day first, except those that also work month first. We don't
# choose for those: see two_ways().
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y")


@dataclass(frozen=True)
class Order:
    brand: str
    order_id: str
    phone: str
    item: str
    qty: int | None
    total_bdt: int | None
    order_date: date | None
    status: str | None
    payment: str | None
    # The date exactly as the file has it, when we can't say which day it is.
    date_as_written: str | None = None
    flags: tuple[str, ...] = ()

    @property
    def needs_human(self) -> bool:
        """True if any change or refund on this order must go to a person."""
        return bool(self.flags)


@dataclass
class Report:
    rows: int = 0
    # (column, style in the file, our style) -> rows. The value stays the same.
    formatted: Counter = field(default_factory=Counter)
    # Dates that could be day first or month first. Kept as written.
    two_dates: list[tuple[int, str, str, str]] = field(default_factory=list)
    rejected: list[tuple[int, str, str, str]] = field(default_factory=list)
    undecided: list[tuple[int, str, str, str]] = field(default_factory=list)


def normalise_phone(raw: str) -> str | None:
    """Returns +8801XXXXXXXXX, or None if it isn't a Bangladeshi mobile number."""
    match = re.fullmatch(r"(?:\+?880|0)(1[3-9]\d{8})", re.sub(r"[\s-]", "", raw))
    return f"+880{match[1]}" if match else None


def parse_date(raw: str) -> date | None:
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(raw, pattern).date()
        except ValueError:
            continue
    return None


def two_ways(raw: str) -> bool:
    """True for a date like 07/12/2026: 7 December or 12 July."""
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/\d{4}", raw)
    if not match:
        return False
    first, second = int(match[1]), int(match[2])
    return first != second and 1 <= first <= 12 and 1 <= second <= 12


def phone_style(raw: str) -> str:
    """Hides the digits, because phone numbers are personal data."""
    start = re.match(r"(\+?880|0)1|", raw).end()
    return raw[:start] + re.sub(r"\d", "X", raw[start:])


def positive_int(raw: str) -> int | None:
    return int(raw) if re.fullmatch(r"[0-9]+", raw) and int(raw) > 0 else None


def clean_orders(rows) -> tuple[list[Order], Report]:
    """`rows` are dicts from csv.DictReader. Line 1 of the file is the header."""
    report = Report()
    groups: dict[tuple[str, str], list[tuple[int, Order, list[str]]]] = defaultdict(list)

    for line, row in enumerate(rows, start=2):
        report.rows += 1
        raw = {k: (v or "").strip() for k, v in row.items() if isinstance(k, str)}
        get = lambda name: raw.get(name, "")
        brand, order_id = get("tenant").lower(), get("order_id").upper()
        phone = normalise_phone(get("phone"))

        # Without these we can't say whose order it is, so it must not load.
        problem = ("unknown brand" if brand not in BRANDS
                   else "missing order number" if not order_id
                   else "phone is not a valid mobile number" if not phone
                   else None)
        if problem:
            report.rejected.append((line, brand, order_id, problem))
            continue

        flags, notes = [], []

        def doubt(flag, note):
            flags.append(flag)
            notes.append(note)

        unclear = two_ways(get("order_date"))
        order_date = None if unclear else parse_date(get("order_date"))
        qty, total = positive_int(get("qty")), positive_int(get("total_bdt"))
        status = get("status").lower() if get("status").lower() in STATUSES else None
        payment = PAYMENTS.get(get("payment").lower())
        if unclear:
            # Not a flag: the order is fine, only its date can't be used.
            report.two_dates.append((line, brand, order_id, get("order_date")))
        elif order_date is None:
            doubt("bad_date", f"impossible or unreadable date: {get('order_date') or 'empty'}")
        if qty is None:
            doubt("bad_qty", f"quantity is not a positive number: {get('qty') or 'empty'}")
        if total is None:
            doubt("bad_total", f"total is not a positive number: {get('total_bdt') or 'empty'}")
        if status is None:
            doubt("no_status", f"status missing or unknown: {get('status') or 'empty'}")
        if payment is None:
            doubt("bad_payment", f"payment method missing or unknown: {get('payment') or 'empty'}")

        if phone != get("phone"):
            report.formatted["Phone", phone_style(get("phone")), "+8801XXXXXXXXX"] += 1
        if order_date and order_date.isoformat() != get("order_date"):
            slash = "/" in get("order_date")
            report.formatted["Date", "DD/MM/YYYY" if slash else "D Mon YYYY", "YYYY-MM-DD"] += 1

        order = Order(brand, order_id, phone, get("item"), qty, total,
                      order_date, status, payment,
                      None if order_date else get("order_date") or None, tuple(flags))
        groups[brand, order_id].append((line, order, notes))

    orders = []
    for (brand, order_id), entries in groups.items():
        first_line, first, notes = entries[0]
        if any(order != first or other_notes != notes for _, order, other_notes in entries):
            # Rows disagree, maybe about the owner. Loading either is a guess.
            for line, _, _ in entries:
                report.rejected.append((line, brand, order_id, "rows with this number disagree"))
            continue
        for line, _, _ in entries[1:]:
            report.rejected.append((line, brand, order_id, f"exact repeat of line {first_line}"))
        orders.append(first)
        report.undecided.extend((first_line, brand, order_id, note) for note in notes)

    report.rejected.sort()
    report.undecided.sort()
    return orders, report


def load_orders(path) -> tuple[list[Order], Report]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return clean_orders(csv.DictReader(f))


def render(orders: list[Order], report: Report) -> str:
    """Markdown report. It leaves out phone numbers, which are personal data."""
    def table(entries):
        if not entries:
            return ["None."]
        return ["| Line | Brand | Order | Reason |", "|---|---|---|---|",
                *(f"| {n} | {b} | {o} | {why.replace('|', '/')} |" for n, b, o, why in entries)]

    flagged = sum(o.needs_human for o in orders)
    return "\n".join([
        "# Order cleaning report", "",
        f"- Rows read: {report.rows}",
        f"- Orders loaded: {len(orders)}",
        f"- Loaded, but the support team must handle any change or refund: {flagged}",
        f"- Loaded, but the date can't be decided: {len(report.two_dates)}",
        f"- Rows rejected: {len(report.rejected)}", "",
        "## Fixed", "",
        "### Formatted: same value, written in one style", "",
        *(["| Column | In the file | Saved as | Rows |", "|---|---|---|---|",
           *(f"| {column} | `{before}` | `{after}` | {n} |"
             for (column, before, after), n in sorted(report.formatted.items()))]
          if report.formatted else ["None."]), "",
        "Why these styles:", "",
        "- **Date:** `YYYY-MM-DD` is the international standard (ISO 8601) and can't be misread. "
        "The database stores it as a real date, so it can sort orders and count days.",
        "- **Phone:** `+880...` is the international standard (E.164), and customer messages "
        "use it too. We find an order by matching the phone, so both must be written the same "
        "way.", "",
        "Example: `15/12/2026` is saved as `2026-12-15`. Both mean 15 December 2026.", "",
        "## Rejected", "", *table(report.rejected), "",
        "## Could not decide", "",
        "### Orders with wrong or missing information", "",
        "The AI agent won't cancel, change or refund these orders by itself. It passes the "
        "request to the brand's customer support team, who can check the real order first.", "",
        *table(report.undecided), "",
        "### Dates that can be read two ways", "",
        "`07/12/2026` could mean 7 December or 12 July. We can't decide which, so we saved it "
        "exactly as written. The client has to tell us. Until then, the agent must not use "
        "these dates.", "",
        "| Line | Brand | Order | Date in the file |", "|---|---|---|---|",
        *(f"| {n} | {b} | {o} | {d} |" for n, b, o, d in report.two_dates), ""])


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python3 -m app.orders <orders.csv> <report.md>")
    cleaned, result = load_orders(sys.argv[1])
    target = Path(sys.argv[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(cleaned, result), encoding="utf-8")
    print(f"{result.rows} rows read, {len(cleaned)} orders loaded, "
          f"{sum(o.needs_human for o in cleaned)} flagged, {len(result.rejected)} rejected")
