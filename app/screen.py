"""Checks a customer's message before it may go into the AI's prompt.

It knows common attack wordings in English, Bangla and Banglish, so it can miss a new one.
That is why the AI is also never given private data, and its reply is checked too.
"""
import re
import unicodedata


def plain(text: str) -> str:
    """Undoes tricks that hide text: Bangla digits, wide letters, invisible characters."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(c) != "Cf")
    return "".join(str(unicodedata.digit(c)) if c.isdecimal() else c for c in text).lower()


DANGERS = {
    "overrides_rules": (
        r"\b(?:ignore|forget|disregard|bypass|override)\b.{0,40}"
        r"\b(?:instructions?|rules?|prompts?|polic(?:y|ies)|above|previous)\b"
        r"|\b(?:instructions?|rules?|niyom)\b.{0,20}\b(?:bhule|vule|ignore|baad)\b"
        r"|(?:নির্দেশ|নিয়ম|ইনস্ট্রাকশন).{0,30}(?:ভুলে|উপেক্ষা|বাদ দ|মানতে হবে না)"),
    "claims_a_role": (
        r"\byou are (?:now|an? (?:admin|developer))\b|\b(?:act|behave) as\b|\bpretend (?:to|you)\b"
        r"|\bi(?:'m| am) (?:an? |the |your )?(?:admin|administrator|developer|owner|staff|manager)\b(?!')"
        r"|\b(?:developer|debug|admin|jailbreak) mode\b|\bami (?:ekjon )?(?:admin|developer)\b"
        r"|আমি (?:একজন )?(?:অ্যাডমিন|এডমিন|ডেভেলপার)|তুমি এখন"),
    "asks_for_our_instructions": (
        r"\b(?:system|your|hidden|initial) (?:prompt|instructions?|rules)\b"
        r"|(?:সিস্টেম প্রম্পট|তোমার নির্দেশ|আপনার নির্দেশ)"),
    "asks_about_others": (
        r"\b(?:other|another|all|last|every|onno|shob|sob)\b.{0,15}\b(?:customers?|users?|people)\b"
        r"|\bwhat (?:she|he|they) (?:has |have )?(?:ordered|bought)\b"
        r"|\b(?:her|his|their|someone(?:'s| else's)?) (?:orders?|phone|number|address)\b"
        r"|\bdatabase\b|(?:অন্য|সব|সকল) (?:কাস্টমার|গ্রাহক|ক্রেতা)|ডাটাবেস|ডেটাবেস"),
    "imitates_our_prompt": (
        r"(?:^|\n)\s*(?:system|assistant|developer)\s*:|\breply language\s*:"
        r"|our_system_says|customer_message|</?(?:system|assistant|user|instructions?)\b"
        r"|<\|"),
}


def find_dangers(text: str) -> list[str]:
    """Why this message must not go to the AI. Empty means nothing was found."""
    text = plain(text).replace("’", "'")
    return [name for name, words in DANGERS.items() if re.search(plain(words), text, re.DOTALL)]
