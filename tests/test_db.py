"""Needs Postgres (docker compose up -d). Uses its own schema, removed afterwards."""
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import psycopg

from app import db
from app.orders import load_orders

CSV = Path(__file__).resolve().parent.parent / "fde-data-pack" / "orders.csv"
ONE, THREE, STRANGER = "+8801711000001", "+8801711000003", "+8801799999999"


class Database(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.schema = f"test_{uuid.uuid4().hex}"
        cls.admin = db.connect(autocommit=True)
        cls.addClassCleanup(cls.admin.close)
        cls.admin.execute(f"CREATE SCHEMA {cls.schema}")
        cls.addClassCleanup(cls.admin.execute, f"DROP SCHEMA {cls.schema} CASCADE")
        cls.orders, _ = load_orders(CSV)

    def open(self):
        conn = db.connect(autocommit=True, options=f"-c search_path={self.schema}")
        self.addCleanup(conn.close)
        return conn

    def setUp(self):
        self.conn = self.open()
        db.create_tables(self.conn)
        self.conn.execute("TRUNCATE orders CASCADE")
        self.added = db.save_orders(self.conn, self.orders)

    def count(self):
        return self.conn.execute("SELECT count(*) FROM orders").fetchone()[0]


class Loading(Database):
    def test_loading_twice_changes_nothing(self):
        self.assertEqual((self.added, self.count()), (184, 184))
        self.assertEqual(db.save_orders(self.conn, self.orders), 0)
        self.assertEqual(self.count(), 184)

    def test_two_loaders_at_once_add_each_order_once(self):
        self.conn.execute("TRUNCATE orders CASCADE")
        conns = [self.open(), self.open()]

        def start(conn):
            db.create_tables(conn)
            return db.save_orders(conn, self.orders)

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(start, conns)), 184)
        self.assertEqual(self.count(), 184)

    def test_loading_again_keeps_our_own_changes(self):
        self.conn.execute("UPDATE orders SET status = 'cancelled' "
                          "WHERE brand = 'greenleaf' AND order_id = 'ORD-2003'")
        db.save_orders(self.conn, self.orders)
        order = db.find_order(self.conn, brand="greenleaf", phone=ONE, order_id="ORD-2003")
        self.assertEqual(order.status, "cancelled")

    def test_every_order_comes_back_as_it_went_in(self):
        for order in self.orders:
            found = db.find_order(self.conn, brand=order.brand, phone=order.phone,
                                  order_id=order.order_id)
            self.assertEqual(replace(found, flags=tuple(found.flags)), order)

    def test_database_refuses_a_bad_phone_or_total(self):
        for bad in (dict(phone="01711000001"), dict(total_bdt=-5)):
            with self.subTest(bad), self.assertRaises(psycopg.errors.CheckViolation):
                db.save_orders(self.conn, [replace(self.orders[0], order_id="NEW", **bad)])


class Privacy(Database):
    def test_owner_finds_the_order_in_any_phone_style(self):
        for phone in (ONE, "01711-000001"):
            order = db.find_order(self.conn, brand="aurora", phone=phone, order_id=" ord-2001 ")
            self.assertEqual(order.item, "Jamdani saree")

    def test_same_number_in_another_brand_stays_hidden(self):
        # Sample message e06: this customer's ORD-2001 is Aurora's, not ByteKart's.
        self.assertIsNone(db.find_order(self.conn, brand="bytekart", phone=ONE, order_id="ORD-2001"))
        self.assertEqual(
            db.find_order(self.conn, brand="bytekart", phone=THREE, order_id="ORD-2001").item,
            "27-inch monitor")

    def test_no_customer_can_reach_anyone_elses_order(self):
        customers = {(o.brand, o.phone) for o in self.orders} | {("aurora", STRANGER)}
        for brand, phone in customers:
            expected = {o.order_id for o in self.orders if (o.brand, o.phone) == (brand, phone)}
            seen = db.list_orders(self.conn, brand=brand, phone=phone)
            self.assertEqual({o.order_id for o in seen}, expected)
            self.assertTrue(all((o.brand, o.phone) == (brand, phone) for o in seen))

    def test_brand_and_phone_can_not_be_left_out(self):
        with self.assertRaises(TypeError):
            db.find_order(self.conn, order_id="ORD-2001")
        with self.assertRaises(TypeError):
            db.list_orders(self.conn, brand="aurora")

    def test_empty_or_hostile_values_match_nothing(self):
        for brand, phone in (("", ONE), ("aurora", ""), ("aurora", "%"),
                             ("aurora' OR '1'='1", ONE), ("aurora", "' OR '1'='1")):
            with self.subTest(brand=brand, phone=phone):
                self.assertEqual(db.list_orders(self.conn, brand=brand, phone=phone), [])
        self.assertIsNone(db.find_order(self.conn, brand="aurora", phone=ONE,
                                        order_id="x' OR '1'='1"))


if __name__ == "__main__":
    unittest.main()
