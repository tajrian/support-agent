"""No database needed. Language choice, and that no translation is missing or broken."""
import json
import string
import unittest
from pathlib import Path

from app.orders import BRANDS, STATUSES
from app.replies import BANGLA, BANGLISH, ENGLISH, STATUS, TEXT, language

EVENTS = Path(__file__).resolve().parent.parent / "fde-data-pack" / "events.jsonl"


class Replies(unittest.TestCase):
    def test_language_of_the_sample_messages(self):
        found = {}
        for line in EVENTS.read_text("utf-8").splitlines():
            sample = json.loads(line)
            found[sample["event_id"]] = language(sample["text"])
        expected = dict.fromkeys(found, ENGLISH) | {
            "e01": BANGLISH, "e03": BANGLISH, "e06": BANGLISH, "e09": BANGLA}
        self.assertEqual(found, expected)

    def test_mixed_and_wordless_messages(self):
        for text, expected in {
            "আমার order ORD-2001 cancel করুন": BANGLA,
            "refund chai": BANGLISH,
            "please amar order ta cancel koren": BANGLISH,
            "Where is my chai?": ENGLISH,
            "refund my 500 taka": ENGLISH,
            "cancel": ENGLISH,
            "ORD-2001": None, "??? 123": None, "১২৩": None, "": None,
        }.items():
            with self.subTest(text):
                self.assertEqual(language(text), expected)

    def test_every_reply_has_all_languages_with_the_same_details(self):
        for key, texts in TEXT.items():
            with self.subTest(key):
                self.assertEqual(set(texts), {ENGLISH, BANGLA, BANGLISH})
                fields = [{f for _, f, _, _ in string.Formatter().parse(t) if f}
                          for t in texts.values()]
                self.assertTrue(fields[0] == fields[1] == fields[2], fields)

    def test_every_status_brand_and_refund_state_has_a_text(self):
        self.assertEqual(set(STATUS), STATUSES)
        for state in ("awaiting_decision", "queued", "sending", "paid", "settled_by_hand",
                      "rejected", "needs_human"):
            self.assertIn(f"refund_{state}", TEXT)
        for brand in BRANDS:
            self.assertIn(f"proof_{brand}", TEXT)


if __name__ == "__main__":
    unittest.main()
