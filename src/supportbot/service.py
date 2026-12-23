"""Chats that remember. Used by both the FastAPI app and the Streamlit demo."""

import re
import uuid

from .bot import SupportBot
from .config import Settings
from .models import ChatResponse, HandoffResponse, Outcome, Reply, Stats
from .storage import Storage

YES = re.compile(
    r"^(yes|yep|yeah|sure|ok(ay)?|please|please do|go ahead|do it)\b[\s\w,.!]{0,20}$", re.I
)
NO = re.compile(r"^(no|nope|not now|no thanks?)\b[\s\w,.!]{0,15}$", re.I)


class UnknownChat(LookupError):
    """There is no handoff offer to accept in this chat."""


class SupportService:
    def __init__(self, bot: SupportBot | None = None, storage: Storage | None = None) -> None:
        settings = bot.settings if bot else Settings()
        self.bot = bot or SupportBot(settings)
        self.storage = storage or Storage(settings.database)

    def chat(self, message: str, chat_id: str | None = None) -> ChatResponse:
        chat_id = chat_id or uuid.uuid4().hex
        history = self.storage.history(chat_id)
        offered = bool(history) and history[-1].outcome == Outcome.HANDOFF_OFFERED
        if offered and YES.match(message.strip()):
            ticket = self.hand_off(chat_id).ticket
            text = f"Done. Our support team has your conversation. Your ticket number is {ticket}."
            reply = Reply(outcome=Outcome.SMALLTALK, text=text)
        elif offered and NO.match(message.strip()):
            text = "No problem, I haven't sent anything. What else can I help with?"
            reply = Reply(outcome=Outcome.SMALLTALK, text=text)
        else:
            reply = self.bot.reply(message, history)
        self.storage.add(chat_id, message, reply)
        return ChatResponse(chat_id=chat_id, reply=reply)

    def hand_off(self, chat_id: str) -> HandoffResponse:
        summary = self.storage.offered_summary(chat_id)
        if summary is None:
            raise UnknownChat(chat_id)
        return HandoffResponse(ticket=self.storage.hand_off(chat_id, summary), summary=summary)

    def stats(self) -> Stats:
        return self.storage.stats()
