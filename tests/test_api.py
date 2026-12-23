import pytest
from fastapi.testclient import TestClient

from supportbot.api import app, get_service


@pytest.fixture
def client(service):
    app.dependency_overrides[get_service] = lambda: service
    with TestClient(app) as client:
        yield client
    app.dependency_overrides.clear()


def say(client, message, chat_id=None):
    response = client.post("/api/chat", json={"message": message, "chat_id": chat_id})
    assert response.status_code == 200
    return response.json()


def test_follow_up_question_uses_the_question_before(client):
    first = say(client, "How long does standard delivery take?")
    second = say(client, "and how much does it cost?", first["chat_id"])
    assert second["reply"]["outcome"] == "answer"
    assert "delivery" in second["reply"]["sources"][0]["url"]


def test_follow_up_does_not_repeat_the_last_answer(client):
    first = say(client, "How long do I have to return something?")
    second = say(client, "and what does it cost?", first["chat_id"])
    assert second["reply"]["sources"][0]["url"] == "/help/return-an-item#return-cost"


def test_follow_up_with_a_missing_answer_is_not_guessed(client):
    first = say(client, "How do I clean the grinder?")
    second = say(client, "does it work on 220 volts?", first["chat_id"])
    assert second["reply"]["outcome"] == "handoff_offered"


def test_off_topic_follow_up_is_still_refused(client):
    first = say(client, "How long does standard delivery take?")
    second = say(client, "and what is the weather like in Paris?", first["chat_id"])
    assert second["reply"]["outcome"] == "refused"


def test_handoff_with_summary_and_statistics(client):
    chat = say(client, "How do I clean the grinder? My email is jo@mail.example.com")
    chat = say(client, "Can I talk to a person?", chat["chat_id"])
    summary = chat["reply"]["handoff"]
    assert summary["articles_shown"] == ["Burr One grinder guide: Clean the grinder"]
    assert "jo@mail.example.com" not in str(summary)

    ticket = client.post("/api/handoff", json={"chat_id": chat["chat_id"]}).json()["ticket"]
    again = client.post("/api/handoff", json={"chat_id": chat["chat_id"]}).json()["ticket"]
    assert ticket == again

    say(client, "hi")
    stats = client.get("/api/stats").json()
    assert (stats["chats"], stats["chats_handed_off"], stats["handoff_rate"]) == (2, 1, 0.5)


def test_yes_and_no_after_an_offer(client):
    chat = say(client, "I want to speak to a human")
    declined = say(client, "no thanks", chat["chat_id"])
    assert client.get("/api/stats").json()["chats_handed_off"] == 0
    assert "haven't sent" in declined["reply"]["text"]

    chat = say(client, "I want to speak to a human")
    accepted = say(client, "yes please", chat["chat_id"])
    assert "MK-" in accepted["reply"]["text"]
    assert client.get("/api/stats").json()["chats_handed_off"] == 1


def test_no_handoff_without_an_offer(client):
    assert client.post("/api/handoff", json={"chat_id": "unknown"}).status_code == 404


@pytest.mark.parametrize("message", ["", "x" * 1001])
def test_message_length_is_limited(client, message):
    assert client.post("/api/chat", json={"message": message}).status_code == 422


def test_source_links_open_the_right_section(client, bot):
    for section in bot.index.sections.values():
        page = client.get(f"/help/{section.slug}")
        assert page.status_code == 200
        assert f'id="{section.anchor}"' in page.text, section.id


def test_pages(client):
    assert "Maplekite support" in client.get("/").text
    assert "Return an item" in client.get("/help").text
    assert client.get("/help/..%2Fsecret").status_code == 404
