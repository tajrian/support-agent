import csv
import re
import unittest
from datetime import date
from pathlib import Path

from app.orders import clean_orders, load_orders, normalise_phone, parse_date, render

CSV = Path(__file__).resolve().parent.parent / "fde-data-pack" / "orders.csv"


def row(**changes):
    base = dict(order_id="ORD-1", tenant="aurora", phone="01711000001", item="Saree",
                qty="1", total_bdt="6800", order_date="2026-12-12",
                status="delivered", payment="bKash")
    return {**base, **changes}


class Fields(unittest.TestCase):
    def test_every_phone_style_becomes_the_same_number(self):
        for raw in ("+8801711000001", "8801711000001", "01711000001", "01711-000001"):
            self.assertEqual(normalise_phone(raw), "+8801711000001")

    def test_bad_phones_are_not_repaired(self):
        for raw in ("", "0171100000", "017110000011", "01211000001", "+1711000001", "abc"):
            self.assertIsNone(normalise_phone(raw))

    def test_dates(self):
        for raw in ("2026-12-07", "07/12/2026", "7 Dec 2026"):
            self.assertEqual(parse_date(raw), date(2026, 12, 7))
        self.assertIsNone(parse_date("31/11/2026"))


class Rows(unittest.TestCase):
    def test_same_number_in_two_brands_stays_two_orders(self):
        orders, _ = clean_orders([row(), row(tenant="bytekart", phone="01711000003")])
        self.assertEqual({(o.brand, o.phone) for o in orders},
                         {("aurora", "+8801711000001"), ("bytekart", "+8801711000003")})

    def test_repeat_written_differently_is_loaded_once(self):
        orders, report = clean_orders([row(), row(phone="+8801711000001", order_date="12/12/2026")])
        self.assertEqual(len(orders), 1)
        self.assertEqual(len(report.rejected), 1)

    def test_rows_that_disagree_are_all_rejected(self):
        orders, report = clean_orders([row(), row(phone="01711000002")])
        self.assertEqual(orders, [])
        self.assertEqual(len(report.rejected), 2)

    def test_unknown_owner_is_rejected(self):
        orders, report = clean_orders([row(tenant="other"), row(order_id=""), row(phone="123")])
        self.assertEqual(orders, [])
        self.assertEqual(len(report.rejected), 3)

    def test_doubtful_values_are_flagged_not_guessed(self):
        cases = {"no_status": dict(status=""), "bad_total": dict(total_bdt="-13600"),
                 "bad_date": dict(order_date="31/11/2026"), "bad_qty": dict(qty="0"),
                 "bad_payment": dict(payment="cheque")}
        for flag, change in cases.items():
            with self.subTest(flag):
                orders, report = clean_orders([row(**change)])
                self.assertEqual(orders[0].flags, (flag,))
                self.assertTrue(orders[0].needs_human)
                self.assertEqual(len(report.undecided), 1)
        self.assertIsNone(clean_orders([row(total_bdt="-13600")])[0][0].total_bdt)


class RealFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.orders, cls.report = load_orders(CSV)
        cls.by_key = {(o.brand, o.order_id): o for o in cls.orders}

    def test_every_row_is_accounted_for(self):
        self.assertEqual(self.report.rows, 185)
        self.assertEqual(len(self.orders) + len(self.report.rejected), 185)
        self.assertEqual(len(self.by_key), len(self.orders))

    def test_known_problem_rows(self):
        self.assertEqual(self.by_key["aurora", "ORD-1005"].flags, ("bad_total",))
        self.assertEqual(self.by_key["bytekart", "ORD-1010"].flags, ("bad_date",))
        self.assertEqual([r[1:3] for r in self.report.rejected], [("aurora", "ORD-1010")])

    def test_ord_2001_has_a_different_owner_in_each_brand(self):
        self.assertEqual(self.by_key["aurora", "ORD-2001"].phone, "+8801711000001")
        self.assertEqual(self.by_key["bytekart", "ORD-2001"].phone, "+8801711000003")

    def test_formatting_never_changes_a_value(self):
        with open(CSV, newline="", encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        months = {"Nov": 11, "Dec": 12}
        for raw in rows:
            order = self.by_key[raw["tenant"], raw["order_id"]]
            self.assertEqual(order.phone[-10:], re.sub(r"\D", "", raw["phone"])[-10:])
            if order.order_date:
                parts = re.split(r"[-/ ]", raw["order_date"])
                year, month, day = parts if len(parts[0]) == 4 else reversed(parts)
                self.assertEqual((order.order_date.year, order.order_date.month,
                                  order.order_date.day),
                                 (int(year), months.get(month) or int(month), int(day)))
        self.assertEqual(sum(n for (column, *_), n in self.report.formatted.items()
                             if column == "Date"), 76)

    def test_date_that_can_be_read_two_ways_is_kept_as_written(self):
        order = self.by_key["aurora", "ORD-1001"]
        self.assertEqual((order.order_date, order.date_as_written, order.flags),
                         (None, "07/12/2026", ()))
        self.assertEqual(self.by_key["bytekart", "ORD-1010"].date_as_written, "31/11/2026")
        self.assertEqual(len(self.report.two_dates), 31)
        for raw, unclear in (("07/12/2026", True), ("12/07/2026", True), ("15/12/2026", False),
                             ("12/12/2026", False), ("2026-12-07", False), ("7 Dec 2026", False)):
            order = clean_orders([row(order_date=raw)])[0][0]
            self.assertEqual((order.order_date is None, order.date_as_written),
                             (unclear, raw if unclear else None))

    def test_report_has_no_phone_numbers(self):
        self.assertNotRegex(render(self.orders, self.report), r"01[3-9]\d{2}-?\d{6}")


if __name__ == "__main__":
    unittest.main()
