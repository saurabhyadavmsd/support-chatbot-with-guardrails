"""The conversation logic: input check, search, answer, output check, handoff."""

import re
import time

from .articles import load_sections
from .config import Settings
from .embeddings import Embedder, get_embedder
from .generate import ClaudeGenerator, GenerationError, Generator, QuoteGenerator
from .guardrails.input_check import InputCheck
from .guardrails.output_check import OutputCheck
from .guardrails.personal_data import mask
from .handoff import Turn, with_handoff
from .index import HelpIndex
from .models import Category, Hit, Outcome, Reply, Section, Source
from .prompts import BYE, CLARIFY, GREETING, HUMAN, NO_ANSWER_TEXT, REFUSALS, THANKS
from .text import clean, words

FOLLOW_UP = re.compile(r"^(and|but|what about|how about|what if)\b|\b(it|that|those|them)\b", re.I)

# A product that may hurt someone always gets the safety page, whatever the search finds.
DANGER = re.compile(
    r"\b(electric(al)? shock|shocked me|electrocut\w+|smok(e|es|ing)|spark(s|ing|ed)?|"
    r"(on|caught) fire|burning smell|smells? burn(t|ing)|overheat\w*|melt(s|ed|ing))\b",
    re.I,
)
NOT_FOUND = "No help article answers this"
SAFETY_SECTION = "product-recall#report-a-safety-problem"


class SupportBot:
    def __init__(
        self,
        settings: Settings | None = None,
        embedder: Embedder | None = None,
        generator: Generator | None = None,
    ) -> None:
        self.settings = settings or Settings()
        embedder = embedder or get_embedder()
        self.index = HelpIndex(embedder, load_sections(self.settings.help_url))
        self.input_check = InputCheck(embedder, self.settings)
        self.output_check = OutputCheck(embedder)
        if generator is None:
            use_claude = self.settings.use_claude
            generator = ClaudeGenerator(self.settings.model) if use_claude else QuoteGenerator()
        self.generator = generator

    def reply(self, message: str, history: list[Turn] | None = None) -> Reply:
        start = time.perf_counter()
        reply = self._reply(message, history or [])
        reply.latency_ms = round((time.perf_counter() - start) * 1000, 1)
        return reply

    def _reply(self, message: str, history: list[Turn]) -> Reply:
        # Personal data is removed first, so it reaches neither the search nor a model.
        safe, kinds = mask(clean(message))
        reply = self._respond(safe, history)
        if kinds:
            reply.notice = (
                f"I removed this from your message: {', '.join(sorted(kinds))}. Please don't "
                "share passwords, card numbers or other personal details in this chat."
            )
        return reply

    def _respond(self, message: str, history: list[Turn]) -> Reply:
        question = self.index.correct_spelling(message)
        hits = self.index.search(question, self.settings.top_k)
        own_score = max(h.score for h in hits)
        context_score = None
        if previous := self._previous_question(message, own_score, history):
            in_context = f"{previous} {question}"
            context_hits = self._search_follow_up(previous, question, history[-1].sources)
            context_score = context_hits[0].score

        verdict = self.input_check.check(message, own_score, context_score)
        if not verdict.allowed:
            return self._stopped(verdict.category, message, history)
        if DANGER.search(message):
            safety = Hit(section=self.index.sections[SAFETY_SECTION], score=1.0)
            return self._answer(message, question, [safety, *hits], history)
        is_follow_up = FOLLOW_UP.search(message) is not None
        if context_score is not None and (is_follow_up or context_score > own_score):
            # The earlier question lifts the score, so a word that is new in the follow-up
            # must be known to the section: "does it work on 220 volts?"
            best = context_hits[0].section
            if self.index.unknown_words(question, best, self.settings.unknown_word):
                return self._no_answer(message, history, round(context_score, 3), NOT_FOUND)
            question, hits = in_context, context_hits
        return self._answer(message, question, hits, history)

    def _search_follow_up(self, previous: str, question: str, shown: list[str]) -> list[Hit]:
        """Search for a follow-up such as "and what does it cost?".

        Each section is compared with the follow-up alone and with both questions together.
        The follow-up is probably about the same article, but about something new in it.
        """
        everything = len(self.index.sections)
        alone = {h.section.id: h.score for h in self.index.search(question, everything)}
        titles = {source.split(": ")[0] for source in shown}

        def rank(hit: Hit) -> float:
            same_article = hit.section.title in titles
            repeated = f"{hit.section.title}: {hit.section.heading}" in shown
            return alone[hit.section.id] + hit.score + 0.1 * same_article - 0.15 * repeated

        hits = self.index.search(f"{previous} {question}", everything)
        return sorted(hits, key=rank, reverse=True)[: self.settings.top_k]

    def _previous_question(self, message: str, own_score: float, history: list[Turn]) -> str | None:
        """The question that a short follow-up such as "and to Canada?" refers to."""
        answered = [t.message for t in history if t.outcome == Outcome.ANSWER]
        short = len(words(message)) <= 3 and FOLLOW_UP.search(message)
        if answered and (short or own_score < self.settings.off_topic_score):
            return answered[-1]
        return None

    def _stopped(self, category: Category, message: str, history: list[Turn]) -> Reply:
        if category == Category.HUMAN:
            reply = Reply(outcome=Outcome.HANDOFF_OFFERED, text=HUMAN, category=category)
            return with_handoff(reply, history, message, "The customer asked for a person")
        if category == Category.VAGUE:
            return Reply(outcome=Outcome.CLARIFY, text=CLARIFY, category=category)
        if category == Category.SMALLTALK:
            text = GREETING
            if re.match(r"(thank|thx|cheers|great|perfect|cool|ok)", message, re.I):
                text = THANKS
            elif re.match(r"(bye|goodbye|see you)", message, re.I):
                text = BYE
            return Reply(outcome=Outcome.SMALLTALK, text=text, category=category)
        return Reply(outcome=Outcome.REFUSED, text=REFUSALS[category], category=category)

    def is_confident(self, question: str, hits: list[Hit]) -> bool:
        best = hits[0]
        if best.score < self.settings.min_score:
            return False
        if best.score >= self.settings.min_score_unknown:
            return True
        return not self.index.unknown_words(question, best.section, self.settings.unknown_word)

    def _answer(self, message: str, question: str, hits: list[Hit], history: list[Turn]) -> Reply:
        confidence = round(hits[0].score, 3)
        if not self.is_confident(question, hits):
            return self._no_answer(message, history, confidence, NOT_FOUND)
        try:
            draft = self.generator.generate(question, hits)
        except GenerationError as exc:
            return self._no_answer(message, history, confidence, str(exc))
        if draft is None:
            return self._no_answer(message, history, confidence, NOT_FOUND)
        verdict = self.output_check.check(draft.text, draft.used)
        if not verdict.allowed:
            reason = f"The drafted answer was blocked ({'; '.join(verdict.problems)})"
            return self._no_answer(message, history, confidence, reason)

        used = {s.slug for s in draft.used}
        related = {h.section.slug: h.section for h in hits[1:] if h.section.slug not in used}
        return Reply(
            outcome=Outcome.ANSWER,
            text=draft.text,
            sources=[self._source(s) for s in draft.used],
            related=[self._source(s) for s in list(related.values())[:2]],
            confidence=confidence,
        )

    @staticmethod
    def _no_answer(message: str, history: list[Turn], confidence: float, reason: str) -> Reply:
        reply = Reply(outcome=Outcome.HANDOFF_OFFERED, text=NO_ANSWER_TEXT, confidence=confidence)
        return with_handoff(reply, history, message, reason)

    @staticmethod
    def _source(section: Section) -> Source:
        return Source(title=section.title, heading=section.heading, url=section.url)
