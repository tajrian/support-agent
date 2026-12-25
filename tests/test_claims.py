"""No database needed."""
import unittest

from app.claims import claims
from app.replies import TEXT


class Claims(unittest.TestCase):
    def test_our_own_replies_are_read_correctly_in_every_language(self):
        expected = {"refund_paid": {"refunded"}, "refund_settled_by_hand": {"refunded"},
                    "refund_queued": {"refund_started"}, "refund_sending": {"refund_started"},
                    "refund_needs_human": {"refund_started"},
                    "cancel_done": {"cancelled"}, "already_cancelled": {"cancelled"},
                    "address_done": {"changed"}}
        for key, texts in TEXT.items():
            for lang, text in texts.items():
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(claims(text), expected.get(key, set()))

    def test_claims_are_found(self):
        for text, claim in {
            "Your money has been refunded.": "refunded",
            "No problem, your order is cancelled.": "cancelled",
            "Not to worry, we'll refund you tomorrow.": "refunded",
            "Your sale order was cancelled": "cancelled",
            "Your address has been updated": "changed",
            "আপনার টাকা ফেরত দেওয়া হয়েছে।": "refunded",
            "রিফান্ড করা হবে": "refunded",
            "আপনার অর্ডার বাতিল করা হয়েছে।": "cancelled",
            "ঠিকানা পরিবর্তন করা হয়েছে": "changed",
            "Apnar refund hoye geche": "refunded",
            "Order ta cancel kora hoyeche": "cancelled",
        }.items():
            with self.subTest(text):
                self.assertIn(claim, claims(text))

    def test_policy_answers_and_denials_are_not_claims(self):
        for text in ("Damaged items are refunded if reported within 24 hours.",
                     "Your order has not been cancelled.",
                     "We can't confirm that it was refunded.",
                     "You can return it within 10 days of delivery.",
                     "২৪ ঘণ্টার মধ্যে জানালে রিফান্ড পাবেন।",
                     "Order ta ekhono cancel kora hoyni."):
            with self.subTest(text):
                self.assertEqual(claims(text), set())


if __name__ == "__main__":
    unittest.main()
