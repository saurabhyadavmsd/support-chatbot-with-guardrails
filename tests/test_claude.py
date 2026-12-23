"""The optional Claude mode, tested against a simulated API: no key and no cost."""

from types import SimpleNamespace as NS

import anthropic
import pytest

from supportbot.generate import ClaudeGenerator
from supportbot.models import Outcome
from supportbot.prompts import SYSTEM_PROMPT


def fake_client(text="", stop_reason="end_turn", cited=(0,), error=None):
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        if error:
            raise error
        block = NS(type="text", text=text, citations=[NS(document_index=i) for i in cited])
        return NS(content=[block], stop_reason=stop_reason)

    return NS(beta=NS(messages=NS(create=create)), calls=calls)


def ask(bot, monkeypatch, client):
    monkeypatch.setattr(bot, "generator", ClaudeGenerator("claude-opus-5-6", client))
    return bot.reply("How long do I have to return an item?")


def test_cited_answer(bot, monkeypatch):
    client = fake_client("You have 30 days from delivery to return an item.")
    reply = ask(bot, monkeypatch, client)
    assert reply.outcome == Outcome.ANSWER
    assert reply.sources
    assert client.calls[0]["system"] == SYSTEM_PROMPT


@pytest.mark.parametrize(
    "client",
    [
        fake_client("NO_ANSWER"),
        fake_client("You have 30 days.", cited=()),
        fake_client("You have 30", stop_reason="max_tokens"),
        fake_client(error=anthropic.APIConnectionError(request=None)),
    ],
    ids=["no answer", "no citation", "cut off", "API down"],
)
def test_everything_else_becomes_a_handoff(bot, monkeypatch, client):
    assert ask(bot, monkeypatch, client).outcome == Outcome.HANDOFF_OFFERED
