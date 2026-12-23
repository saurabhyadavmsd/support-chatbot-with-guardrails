import pytest

from supportbot.bot import SupportBot
from supportbot.config import Settings
from supportbot.service import SupportService
from supportbot.storage import Storage


@pytest.fixture(scope="session")
def bot() -> SupportBot:
    return SupportBot(Settings(use_claude=False, help_url="/help/{slug}#{anchor}"))


@pytest.fixture
def service(bot) -> SupportService:
    return SupportService(bot, Storage(":memory:"))
