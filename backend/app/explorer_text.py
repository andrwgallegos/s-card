"""Prepare a public SMS display copy without changing the original record.

Contact masking is heuristic. Names, locations, obfuscated contacts and other
sensitive information can remain, so this is not a de-identification guarantee.
"""
import re

_EMAIL = re.compile(r"(?i)(?<![\w.+-])[\w.+-]+@(?:[\w-]+\.)+[a-z]{2,63}\b")
_URL = re.compile(
    r"(?i)\b(?:https?://|www\.)[^\s<>\"']+"
    r"|(?<![@\w])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+"
    r"(?:com|org|net|co\.uk|ac\.uk|info|biz|mobi|me|io|tv|uk)"
    r"\b(?:/[^\s<>\"']*)?"
)
_PHONE = re.compile(r"(?<!\w)\+?\d[\d(). -]{5,}\d(?!\w)")
_SHORT_CODE = re.compile(r"(?i)\b((?:call|text|sms|send|reply)(?:\s+\w+){0,3}\s+(?:to\s+)?)\b(\d{5,6})\b")


def normalize_whitespace(text):
    return " ".join(text.split())


def prepare_display_text(text):
    """Return whitespace-normalized contact-masked text and replacement counts."""
    text = normalize_whitespace(text)
    text, emails = _EMAIL.subn("[EMAIL]", text)
    text, urls = _URL.subn("[URL]", text)
    phones = 0

    def mask_phone(match):
        nonlocal phones
        if len(re.sub(r"\D", "", match.group())) >= 7:
            phones += 1
            return "[PHONE]"
        return match.group()

    text = _PHONE.sub(mask_phone, text)

    def mask_short_code(match):
        nonlocal phones
        phones += 1
        return match.group(1) + "[PHONE]"

    text = _SHORT_CODE.sub(mask_short_code, text)
    return normalize_whitespace(text), {"email": emails, "url": urls, "phone": phones}
