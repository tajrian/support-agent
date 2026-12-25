"""Finds claims that something was refunded, cancelled or changed, in all three languages.

Only used on the AI's answers to general questions: it may claim only what the customer's
orders show. What our code did is always told in our own fixed words. This matches common
wordings, so it can miss an unusual one. When unsure it finds a claim, and a person answers.
"""
import re
import unicodedata

_DONE_BN = r"(?:\s*(?:করা|হয়ে|করে|দেওয়া|সম্পন্ন))*\s*(?:হয়েছে|গেছে|করেছি|দিয়েছি|দিয়েছে|হবে|পাবেন)"
_DONE_BL = (r"(?:\s+(?:ta|kora|hoye|kore|dewa|deya|complete|done))*"
            r"\s+(?:hoyeche|hoyechhe|hoise|geche|gese|korechi|korsi|diyechi|diyeche|disi|hobe|paben)")

CLAIMS = {
    "refunded": (
        r"\brefunded\b|\brefund\b.*\b(?:done|complete[d]?|sent|issued|approved|successful)\b"
        r"|\bsettled your refund\b|\bapproved\b.*\brefund\b|(?:\bwill|'ll)\b.*\brefund\b"
        r"|\b(?:sent|returned|gave)\b.*\bmoney\b"
        rf"|(?:রিফান্ড|ফেরত|অনুমোদন|রিফান্ড মিটিয়ে){_DONE_BN}"
        rf"|\b(?:refund|ferot|approve){_DONE_BL}|\brefund mitiye\b"),
    "refund_started": (
        r"\brefund\b.*\b(?:being processed|processing|in progress|on its way)\b"
        r"|রিফান্ডের কাজ চলছে|\brefund er kaj cholche\b"),
    "cancelled": (
        r"\bcancell?ed\b|(?:\bwill|'ll)\b.*\bcancel\b"
        rf"|(?:বাতিল|ক্যান্সেল|ক্যানসেল){_DONE_BN}|\b(?:batil|cancel){_DONE_BL}"),
    "changed": (
        r"\b(?:changed|updated)\b|(?:\bwill|'ll)\b.*\b(?:change|update)\b"
        rf"|(?:পরিবর্তন|বদল|আপডেট){_DONE_BN}|\b(?:poriborton|change|update){_DONE_BL}"),
}
# "Items are refunded if reported in time" is policy, not a claim about this order.
CONDITION = (r"\b(?:if|once|unless|whether|jodi|hole|korle|janale|chaile|thakle)\b"
             r"|যদি|হলে|করলে|জানালে|চাইলে|থাকলে")
NEGATION = r"\b(?:not|nothing|never|cannot|can|could|kono|hoyni|na)\b|n't\b|হয়নি|কোনো"


def _same_form(text: str) -> str:
    # Bangla letters such as য় can be stored in two ways.
    return unicodedata.normalize("NFKC", text).replace("’", "'").lower()


def claims(text: str) -> set[str]:
    found = set()
    for sentence in re.split(r"[.!?।\n]+", _same_form(text)):
        if re.search(_same_form(CONDITION), sentence):
            continue
        for part in re.split(r"[,;:]\s", sentence):
            if not re.search(_same_form(NEGATION), part):
                found |= {name for name, words in CLAIMS.items()
                          if re.search(_same_form(words), part)}
    return found
