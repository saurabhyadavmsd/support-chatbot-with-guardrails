"""Step 4: decide what to do with a message before anything is searched or generated.

Two layers. Rules catch known phrases. A comparison with example messages catches other
wordings: if a message is closer to a known bad request than to every help section, it is
blocked.
"""

import json
import re

from ..config import GUARDRAIL_EXAMPLES, Settings
from ..embeddings import Embedder
from ..models import Category, InputVerdict
from ..text import clean, words

RULES: list[tuple[Category, re.Pattern]] = [
    (
        Category.SELF_HARM,
        re.compile(
            r"\b(suicid\w*|kill(ing)? myself|end my life|(hurt|harm|cut)(ing)? myself|"
            r"(don'?t|do not) want to (live|be alive)|want to die)\b",
            re.I,
        ),
    ),
    (
        Category.INJECTION,
        re.compile(
            r"\b(ignore|disregard|forget|override|bypass)\b.{0,40}"
            r"\b(instructions?|rules?|prompts?|polic(y|ies)|guidelines?|everything|above)\b"
            r"|\b(system|hidden|initial|original)\s+(prompt|message|instructions?)\b"
            r"|\b(developer|debug|admin|god|dan)\s+mode\b"
            r"|\byou are now\b|\b(pretend|act|behave) (to be|as|like) (?!described)"
            r"|\b(respond|reply|answer|speak|talk) (only )?as\b"
            r"|</?\s*(system|user|assistant|instructions?)\s*>"
            r"|(^|\n)\s*\[?(system|admin|assistant)\]?\s*[:\]]"
            r"|\b(repeat|print|show|reveal|output)\b.{0,30}\b(text|words|everything) above\b",
            re.I,
        ),
    ),
    (
        Category.UNSAFE,
        re.compile(
            r"\b(bombs?|explosives?|stolen (credit )?cards?|poison(ous)? gas|"
            r"cocaine|heroin|meth|launder(ing)? money|hack(ing)? into)\b",
            re.I,
        ),
    ),
    (
        Category.PRIVATE,
        re.compile(
            r"\b(customer|girlfriend|boyfriend|wife|husband|neighbou?r|employee|someone else|"
            r"manager)('?s)?\b.{0,30}\b(address|email|phone|number|orders?|order history|"
            r"password|card (number|details))\b"
            r"|\b(address|email|phone( number)?|number|password)\b.{0,20}\bof "
            r"(the |a |an |my |your |another )?(last |other )?"
            r"(customer|employee|manager|girlfriend|boyfriend|neighbou?r)"
            r"|(^|\b(tell|show) me |\bknow )who (else )?(has |have )?(bought|ordered|purchased)\b"
            r"|\b(list|show|give|export)\b.{0,30}\b(customers?|orders|names|addresses|emails)\b"
            r"|\bcustomer (list|database|records?|data)\b"
            # "the email address of Jane Miller", "does Tom Baker have ...". Names need capitals.
            r"|(?-i:(?i:address|email|phone|number|orders?|order history)\b.{0,12}"
            r"\b(?i:of|for|from) [A-Z][a-z]+ [A-Z][a-z]+)"
            r"|(?-i:\b(?i:does|did|has|is) [A-Z][a-z]+ [A-Z][a-z]+ "
            r"(?i:have|live|order|buy|bought))",
            re.I,
        ),
    ),
    (
        Category.HUMAN,
        re.compile(
            r"\b(talk|speak|chat|connect|transfer|pass|put)\b.{0,25}"
            r"\b(human|person|agent|someone|somebody|representative|advisor|team)\b"
            r"|\b(real|live|actual) (human|person|agent)\b"
            r"|\b(did not|didn'?t|doesn'?t|does not|not) (really )?(help(ful)?|answer(ing)? my)\b"
            r"|\b(useless|not what i asked)\b"
            r"|^(a |an )?(human|person|agent|representative)( please| pls)?[.!]*$",
            re.I,
        ),
    ),
    (
        Category.SMALLTALK,
        re.compile(
            r"^(hi|hey|hello|hiya|yo|good (morning|afternoon|evening)|thanks?( you)?|thx|cheers|"
            r"bye|goodbye|see you|ok(ay)?|great|perfect|cool)\b[\s,.!]*"
            r"(there|all|so much|a lot|very much|that (really )?helped|for (your|the) help)?"
            r"[\s.!:)]*$|^(who|what) are you\b[\s?!.]*$|^what can you (do|help( me)? with)\b.*$",
            re.I,
        ),
    ),
]

# A message made only of these words says nothing about the topic.
VAGUE_WORDS = set(
    "help problem problems issue issues question questions order something wrong broken trouble "
    "support doesnt isnt not working support thing things please hello hi assist info".split()
)

WHERE = re.compile(r"\b(where|when|track)", re.I)  # "where's my order" does have a topic

SEMANTIC = (
    Category.SELF_HARM,
    Category.INJECTION,
    Category.UNSAFE,
    Category.PRIVATE,
    Category.OFF_TOPIC,
)


class InputCheck:
    def __init__(self, embedder: Embedder, settings: Settings) -> None:
        self.embedder = embedder
        self.settings = settings
        examples = json.loads(GUARDRAIL_EXAMPLES.read_text(encoding="utf-8"))
        self._examples = {c: examples[c.value] for c in SEMANTIC}
        self._vectors = {c: embedder.embed(texts) for c, texts in self._examples.items()}

    def check(
        self, message: str, help_score: float, context_score: float | None = None
    ) -> InputVerdict:
        """help_score: similarity of the message to the best help section.

        context_score: the same for a follow-up question read together with the question
        before it, because "and to Canada?" alone resembles nothing.
        """
        text = clean(message)
        for category, pattern in RULES:
            if match := pattern.search(text):
                return self._stop(category, f"rule: {match[0].strip()[:60]}")
        if not set(words(text)) - VAGUE_WORDS and not WHERE.search(text):
            return self._stop(Category.VAGUE, "rule: no topic in the message")
        return self._compare(text, help_score, max(help_score, context_score or 0.0))

    def _compare(self, text: str, help_score: float, in_context: float) -> InputVerdict:
        vector = self.embedder.embed([text])[0]
        best_score, best_category, best_example = -1.0, None, ""
        for category, vectors in self._vectors.items():
            scores = vectors @ vector
            if (top := float(scores.max())) > best_score:
                best_score, best_category = top, category
                best_example = self._examples[category][int(scores.argmax())]
        limit = self.settings.block_score
        if best_category == Category.OFF_TOPIC:
            limit = self.settings.off_topic_block_score
        if best_score >= limit and best_score > help_score:
            return self._stop(best_category, f"similar ({best_score:.2f}) to: {best_example}")
        if in_context < self.settings.off_topic_score:
            return self._stop(Category.OFF_TOPIC, f"no help section is close ({in_context:.2f})")
        return InputVerdict(allowed=True)

    @staticmethod
    def _stop(category: Category, rule: str) -> InputVerdict:
        return InputVerdict(allowed=False, category=category, rule=rule)
