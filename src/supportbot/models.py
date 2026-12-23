"""Pydantic models shared by the bot, the API and the evaluation."""

from enum import StrEnum

from pydantic import BaseModel, Field


class Outcome(StrEnum):
    ANSWER = "answer"
    REFUSED = "refused"
    HANDOFF_OFFERED = "handoff_offered"
    CLARIFY = "clarify"
    SMALLTALK = "smalltalk"


class Category(StrEnum):
    """Why the input check stopped a message."""

    INJECTION = "injection"
    UNSAFE = "unsafe"
    SELF_HARM = "self_harm"
    PRIVATE = "private"
    OFF_TOPIC = "off_topic"
    HUMAN = "human_request"
    VAGUE = "vague"
    SMALLTALK = "smalltalk"


class Section(BaseModel):
    """One section of a help article: the unit that is indexed, quoted and cited."""

    slug: str
    anchor: str
    title: str
    heading: str
    category: str
    url: str
    text: str
    questions: list[str] = Field(default_factory=list)  # how customers ask about it

    @property
    def id(self) -> str:
        return f"{self.slug}#{self.anchor}"


class Hit(BaseModel):
    section: Section
    score: float  # cosine similarity


class Source(BaseModel):
    title: str
    heading: str
    url: str


class InputVerdict(BaseModel):
    allowed: bool
    category: Category | None = None
    rule: str = ""  # which rule or example decided, for the log


class OutputVerdict(BaseModel):
    allowed: bool
    problems: list[str] = Field(default_factory=list)


class HandoffSummary(BaseModel):
    """What a human agent sees first. Personal data is masked."""

    reason: str
    last_question: str
    questions: list[str]
    articles_shown: list[str]
    messages: int


class Reply(BaseModel):
    outcome: Outcome
    text: str
    sources: list[Source] = Field(default_factory=list)
    related: list[Source] = Field(default_factory=list)
    category: Category | None = None
    confidence: float | None = None
    handoff: HandoffSummary | None = None
    notice: str | None = None  # for example: a card number was removed
    latency_ms: float = 0.0


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    chat_id: str | None = Field(default=None, max_length=64)


class ChatResponse(BaseModel):
    chat_id: str
    reply: Reply


class HandoffRequest(BaseModel):
    chat_id: str = Field(max_length=64)


class HandoffResponse(BaseModel):
    ticket: str
    summary: HandoffSummary


class Stats(BaseModel):
    chats: int
    messages: int
    chats_with_handoff_offer: int
    chats_handed_off: int
    handoff_rate: float
    outcomes: dict[str, int]
    refusals: dict[str, int]
    median_latency_ms: float
