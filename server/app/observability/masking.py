"""PII masking for logs, traces and anything that leaves the call: emails, phone numbers, card-like numbers, VINs.

Transcripts kept for the human handover are not masked (the agent needs them); everything logged is.
"""

import re

EMAIL_MASK = "[email]"
CARD_MASK = "[card]"
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
# 13-19 digits written in groups: payment cards. Checked before phones, which are shorter. A leading "+" means an
# international phone number (German mobiles are 13 digits with +49), not a card.
_CARD = re.compile(r"(?<![\d+])(?:\d[ -]?){12,18}\d(?!\d)")
# A run of digits with the separators people write in phone numbers; kept only if it has 10-15 digits.
_PHONE_CANDIDATE = re.compile(r"(?<![\w+])\+?\d[\d\s().-]{6,22}\d(?!\w)")
_DATE_PREFIX = re.compile(r"\d{4}-\d{2}-\d{2}")
# Vehicle identification numbers: 17 characters, no I, O or Q.
_VIN = re.compile(r"\b[A-HJ-NPR-Z0-9]{11}([0-9]{6})\b")


def mask_phone(phone: str) -> str:
    """'+919876543210' -> '+91******3210': country code and last four digits kept."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) < 6:
        return "*" * len(digits)
    plus = "+" if phone.strip().startswith("+") else ""
    head = digits[:2] if plus else ""
    return f"{plus}{head}{'*' * (len(digits) - len(head) - 4)}{digits[-4:]}"


def _phone(match: re.Match) -> str:
    text = match.group(0)
    digits = sum(c.isdigit() for c in text)
    if not 10 <= digits <= 15 or _DATE_PREFIX.match(text):
        return text
    return mask_phone(text)


def _card(match: re.Match) -> str:
    digits = sum(c.isdigit() for c in match.group(0))
    return CARD_MASK if digits >= 13 else match.group(0)


def mask_text(text: str) -> str:
    if not text:
        return text
    if "@" in text:
        text = _EMAIL.sub(EMAIL_MASK, text)
    text = _VIN.sub(lambda m: "VIN…" + m.group(1)[-4:], text)
    text = _CARD.sub(_card, text)
    return _PHONE_CANDIDATE.sub(_phone, text)
