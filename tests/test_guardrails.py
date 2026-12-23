import pytest

from supportbot.guardrails.personal_data import mask
from supportbot.prompts import SYSTEM_PROMPT


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("write to jo.doe+x@mail.example.com", "email address"),
        ("card 4111-1111-1111-1111", "card number"),
        ("call +1 (312) 555-0198", "phone number"),
        ("my password is hunter2", "password or code"),
        ("SSN 078-05-1120", "ID number"),
    ],
)
def test_personal_data_is_masked(text, kind):
    masked, kinds = mask(text)
    assert kind in kinds
    assert "removed]" in masked


@pytest.mark.parametrize(
    "text",
    [
        "Delivery takes 3 to 5 working days and costs $5",
        "Email help@maplekite.example or call +1 555-0142",
        "my order number is 1234567",
        "I forgot my password",
    ],
)
def test_normal_text_is_left_alone(text):
    assert mask(text) == (text, set())


@pytest.fixture(scope="module")
def returns(bot):
    return bot.index.sections["return-an-item#return-window"]


def test_faithful_paraphrase_is_allowed(bot, returns):
    draft = "You have 30 days from delivery to return an item. It must be unused."
    assert bot.output_check.check(draft, [returns]).allowed


@pytest.mark.parametrize(
    ("draft", "problem"),
    [
        ("You can return items within 90 days.", "number"),
        ("We'll refund you today.", "promise"),
        ("See https://example.org for details.", "link"),
        (SYSTEM_PROMPT[:200], "system prompt"),
        ("Our founder likes sailing across the Atlantic.", "unsupported"),
    ],
)
def test_bad_draft_is_blocked(bot, returns, draft, problem):
    verdict = bot.output_check.check(draft, [returns])
    assert not verdict.allowed
    assert any(problem in p for p in verdict.problems)


def test_answer_without_a_source_is_blocked(bot):
    assert not bot.output_check.check("Returns are free.", []).allowed


def test_no_article_is_blocked_by_the_output_check(bot):
    """Quoting any section word for word must pass."""
    for section in bot.index.sections.values():
        verdict = bot.output_check.check(section.text, [section])
        assert verdict.allowed, (section.id, verdict.problems)
