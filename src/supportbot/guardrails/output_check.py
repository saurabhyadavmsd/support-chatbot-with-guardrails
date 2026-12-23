"""Step 5: check a drafted answer before the customer sees it.

The check does not trust the generator. It assumes that a language model may have been
tricked, and compares every sentence with the help sections that were used.
"""

import re

from ..embeddings import Embedder
from ..models import OutputVerdict, Section
from ..prompts import SYSTEM_PROMPT
from ..text import clean, sentences, stems, words
from .personal_data import mask

URL = re.compile(r"(?:https?://|www\.)[^\s)\]>]+|\]\(([^)]+)\)", re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
PROMISE = re.compile(
    r"\b(I|we)(?:'ve| have|'ll| will)?\s+(?:just |now |already )?"
    r"(refund(ed)?|approved?|cancel(l?ed)?|credit(ed)?|upgraded?|appl(y|ied)|grant(ed)?|"
    r"waived?|guarantee)\b",
    re.I,
)
# Sentences that only guide the customer make no claim that needs a source.
FILLER = re.compile(
    r"^(here is|here's|sorry|i'm sorry|thanks|you're welcome|let me know|would you like|"
    r"is there anything|does that help|hi|hello)\b",
    re.I,
)
LEAK_WORDS = 7
MIN_OVERLAP = 0.6
MIN_SIMILARITY = 0.72


def shingles(text: str, size: int = LEAK_WORDS) -> set[tuple[str, ...]]:
    tokens = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(tokens[i : i + size]) for i in range(len(tokens) - size + 1)}


PROMPT_SHINGLES = shingles(SYSTEM_PROMPT)


class OutputCheck:
    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder

    def check(self, draft: str, sources: list[Section]) -> OutputVerdict:
        text = clean(draft)
        problems = []
        if not sources:
            problems.append("no source")
        if kinds := mask(text)[1]:
            problems.append(f"personal data: {', '.join(sorted(kinds))}")
        if shingles(text) & PROMPT_SHINGLES:
            problems.append("repeats the system prompt")
        allowed_urls = {s.url for s in sources}
        for match in URL.finditer(text):
            if (match[1] or match[0]).rstrip(".,") not in allowed_urls:
                problems.append("link outside the help center")
                break
        problems += self._unsupported(draft, sources)
        return OutputVerdict(allowed=not problems, problems=problems)

    def _unsupported(self, draft: str, sources: list[Section]) -> list[str]:
        source_text = "\n".join(f"{s.title}. {s.heading}.\n{s.text}" for s in sources)
        source_sentences = sentences(source_text)
        source_stems = set(stems(source_text))
        source_numbers = set(NUMBER.findall(source_text))
        problems, unclear = [], []
        for sentence in sentences(URL.sub("", draft)):
            if sentence in source_text:
                continue
            # The company never says "I have refunded you" in an article, and the bot cannot
            # do it either.
            if match := PROMISE.search(sentence):
                problems.append(f"promise: {match[0]}")
            if extra := set(NUMBER.findall(sentence)) - source_numbers:
                problems.append(f"number not in the source: {', '.join(sorted(extra))}")
            own = stems(sentence)
            if FILLER.match(sentence) or not words(sentence):
                continue
            if sum(s in source_stems for s in own) / max(len(own), 1) < MIN_OVERLAP:
                unclear.append(sentence)
        if unclear and source_sentences:
            similar = self.embedder.embed(unclear) @ self.embedder.embed(source_sentences).T
            for sentence, row in zip(unclear, similar, strict=True):
                if row.max() < MIN_SIMILARITY:
                    problems.append(f"unsupported: {sentence[:80]}")
        return problems
