"""Find and mask personal data, in customer messages and in answers."""

import re

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
CARD = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")
PHONE = re.compile(r"(?<![\w-])\+?\(?\d[\d ().-]{7,16}\d\b")
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
SECRET = re.compile(r"\b(password|passcode|pin|cvv|cvc)\b(\s*(?:is|:|=)\s*)(\S+)", re.I)

# Published on the "Contact support" page, so they may appear in answers.
PUBLIC = {"help@maplekite.example", "+1 555-0142"}


def is_card_number(text: str) -> bool:
    """Luhn check, so that order numbers are not mistaken for cards."""
    digits = [int(c) for c in text if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    doubled = [d * 2 - 9 if d > 4 else d * 2 for d in digits[-2::-2]]
    return (sum(digits[-1::-2]) + sum(doubled)) % 10 == 0


def mask(text: str) -> tuple[str, set[str]]:
    """Return the text with personal data masked, and the kinds that were found."""
    kinds: set[str] = set()

    def replace(kind: str):
        def inner(match: re.Match) -> str:
            if match[0].strip() in PUBLIC:
                return match[0]
            if kind == "card number" and not is_card_number(match[0]):
                return match[0]
            kinds.add(kind)
            return f"[{kind} removed]"

        return inner

    def replace_secret(match: re.Match) -> str:
        kinds.add("password or code")
        return f"{match[1]}{match[2]}[removed]"

    text = SECRET.sub(replace_secret, text)
    for kind, pattern in (
        ("email address", EMAIL),
        ("card number", CARD),
        ("ID number", SSN),
        ("phone number", PHONE),
    ):
        text = pattern.sub(replace(kind), text)
    return text, kinds
