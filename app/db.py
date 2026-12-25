"""Database connection, tables, and the only ways to read a customer's orders.

Load the orders:  python -m app.db fde-data-pack/orders.csv
"""
import os
import sys
from dataclasses import astuple, fields
from pathlib import Path

import psycopg
from psycopg.rows import class_row

from app.orders import Order, load_orders, normalise_phone
from app.policies import add_first_versions

LOCAL_URL = "postgresql://support:localdev@127.0.0.1:5432/support"
SCHEMA = Path(__file__).with_name("schema.sql")
COLUMNS = ", ".join(f.name for f in fields(Order))


def connect(**options) -> psycopg.Connection:
    return psycopg.connect(os.environ.get("DATABASE_URL", LOCAL_URL),
                           connect_timeout=5, **options)


def create_tables(conn) -> None:
    with conn.transaction():
        # One at a time, so two copies of the service can start together.
        conn.execute("SELECT pg_advisory_xact_lock(20261223)")
        conn.execute(SCHEMA.read_text(encoding="utf-8"))
        add_first_versions(conn)


def save_orders(conn, orders) -> int:
    """Adds orders we don't have yet and returns how many were new.

    Existing orders are left alone: our copy may already record a cancel or an
    address change that the client's export doesn't know about.
    """
    marks = ", ".join(["%s"] * len(fields(Order)))
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            f"INSERT INTO orders ({COLUMNS}) VALUES ({marks}) "
            "ON CONFLICT (brand, order_id) DO NOTHING",
            [(*astuple(o)[:-1], list(o.flags)) for o in orders])
        return cur.rowcount


# Both lookups need brand and phone by name. A missing one is an error, and an
# unusable one matches nothing. Neither says whether someone else has the order.

def find_order(conn, *, brand: str, phone: str, order_id: str) -> Order | None:
    with conn.cursor(row_factory=class_row(Order)) as cur:
        return cur.execute(
            f"SELECT {COLUMNS} FROM orders WHERE brand = %s AND phone = %s AND order_id = %s",
            (brand, normalise_phone(phone), order_id.strip().upper())).fetchone()


def list_orders(conn, *, brand: str, phone: str) -> list[Order]:
    with conn.cursor(row_factory=class_row(Order)) as cur:
        return cur.execute(
            f"SELECT {COLUMNS} FROM orders WHERE brand = %s AND phone = %s "
            "ORDER BY order_date DESC NULLS LAST, order_id",
            (brand, normalise_phone(phone))).fetchall()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m app.db <orders.csv>")
    cleaned, _ = load_orders(sys.argv[1])
    with connect() as connection:
        create_tables(connection)
        added = save_orders(connection, cleaned)
        total = connection.execute("SELECT count(*) FROM orders").fetchone()[0]
    print(f"{len(cleaned)} clean orders, {added} new, {total} in the database")
