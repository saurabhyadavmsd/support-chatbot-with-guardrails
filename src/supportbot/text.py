"""Small text helpers used by the search and by the guardrails."""

import re
import unicodedata

# Words that say nothing about the topic of a question.
STOPWORDS = set(
    "a about also am an and any anyone anything are arent as asked asking at be been best big "
    "bit bought but buy by came can cant come could did didnt do does doesnt dont for from gave "
    "get getting give go going good got had has hasnt have havent he her him his how i id if "
    "ill im in is isnt it its ive just know like many me mind much my need new no not now of "
    "off old on one or our please really say she should small so some someone something still "
    "suddenly supposed sure take tell that the their them then there these they think this to "
    "today too up us use used want was wasnt we went were what whats when where wheres which "
    "who why will with wont work works would yesterday you your".split()
)
INVISIBLE = re.compile(r"[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")


def clean(text: str) -> str:
    """Undo tricks that make text look different to a filter than to a reader."""
    text = INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    return re.sub(r"\s+", " ", text.replace("’", "'").replace("‘", "'")).strip()


def stem(word: str) -> str:
    """A crude stemmer: enough to match "returns" with "return"."""
    for ending in ("ing", "ies", "ied", "es", "ed", "s"):
        if word.endswith(ending) and len(word) - len(ending) >= 4:
            return word[: -len(ending)]
    return word


def words(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", text.lower().replace("'", ""))
    return [t for t in tokens if t not in STOPWORDS]


def stems(text: str) -> list[str]:
    return [stem(w) for w in words(text)]


def sentences(text: str) -> list[str]:
    text = re.sub(r"(?m)^\s*(?:\d+\.|[-*])\s+", "", text)
    parts = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [p.strip() for p in parts if re.search(r"[a-zA-Z]{2}", p)]
