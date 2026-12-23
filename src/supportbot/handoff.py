"""Step 6: summarise a conversation for the human who takes over."""

from pydantic import BaseModel

from .guardrails.personal_data import mask
from .models import HandoffSummary, Outcome, Reply


class Turn(BaseModel):
    """One question with the bot's reply."""

    message: str
    outcome: Outcome
    sources: list[str] = []


def summarise(history: list[Turn], message: str, reason: str) -> HandoffSummary:
    """Only facts from the chat, so an agent can rely on it. No text is generated."""
    questions = [
        t.message for t in history if t.outcome in (Outcome.ANSWER, Outcome.HANDOFF_OFFERED)
    ]
    asks_for_human = reason == "The customer asked for a person"
    last = questions[-1] if asks_for_human and questions else message
    if not asks_for_human:
        questions = [*questions, message]
    return HandoffSummary(
        reason=reason,
        last_question=mask(last)[0],
        questions=[mask(q)[0] for q in dict.fromkeys(questions)][-6:],
        articles_shown=list(dict.fromkeys(s for t in history for s in t.sources)),
        messages=len(history) + 1,
    )


def with_handoff(reply: Reply, history: list[Turn], message: str, reason: str) -> Reply:
    reply.outcome = Outcome.HANDOFF_OFFERED
    reply.handoff = summarise(history, message, reason)
    return reply
