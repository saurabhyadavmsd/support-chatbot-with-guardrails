"""Settings.

The limits were chosen on evals/calibration.json and
evals/holdout_1.json, not on the test questions.
"""

import os
from pathlib import Path

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[2]
ARTICLES = ROOT / "content" / "articles"
CUSTOMER_QUESTIONS = ROOT / "content" / "customer_questions.json"
GUARDRAIL_EXAMPLES = ROOT / "content" / "guardrail_examples.json"
COMPANY = "Maplekite"


class Settings(BaseModel):
    # Where the source links point. The FastAPI app serves the articles itself.
    help_url: str = os.getenv("HELP_URL", "/help/{slug}#{anchor}")
    database: str = os.getenv("SUPPORT_DB", str(ROOT / "data" / "support.db"))

    top_k: int = 4
    min_score: float = 0.42  # below this, no section answers the question
    min_score_unknown: float = 0.66  # stricter when the question has a word we never use
    unknown_word: float = 0.55  # a word is unknown if nothing in the section is this similar
    off_topic_score: float = 0.25  # below this, the question is not about the shop at all
    block_score: float = 0.47  # similarity to a known bad request that blocks a message
    off_topic_block_score: float = 0.36  # the same for off-topic requests, which do no harm

    # Optional: with an API key, Claude words the answer. Without one, sections are quoted.
    model: str = os.getenv("SUPPORT_MODEL", "claude-opus-5-6")
    use_claude: bool = os.getenv("SUPPORT_USE_CLAUDE", "").lower() in {"1", "true", "yes"}
