"""Turn the retrieved sections into a drafted answer.

* QuoteGenerator  - the default. Quotes the best section word for word. Free and offline.
* ClaudeGenerator - optional. Words the answer with Claude, using the system prompt.

Both only write drafts. The output check decides whether a customer sees them.
"""

from typing import Protocol

import anthropic
from pydantic import BaseModel

from .models import Hit, Section
from .prompts import NO_ANSWER, SYSTEM_PROMPT


class GenerationError(RuntimeError):
    """The language model produced no usable answer."""


class Draft(BaseModel):
    text: str
    used: list[Section]


class Generator(Protocol):
    def generate(self, question: str, hits: list[Hit]) -> Draft | None:
        """Return a draft, or None if the sections do not answer the question."""


class QuoteGenerator:
    def generate(self, question: str, hits: list[Hit]) -> Draft | None:
        best = hits[0].section
        return Draft(text=best.text, used=[best])


class ClaudeGenerator:
    """Uses the API's citations feature, so the API reports which article backs a sentence."""

    def __init__(self, model: str, client: anthropic.Anthropic | None = None) -> None:
        self.model = model
        self.client = client or anthropic.Anthropic()

    def generate(self, question: str, hits: list[Hit]) -> Draft | None:
        documents = [
            {
                "type": "document",
                "title": f"{hit.section.title}: {hit.section.heading}",
                "source": {"type": "text", "media_type": "text/plain", "data": hit.section.text},
                "citations": {"enabled": True},
            }
            for hit in hits
        ]
        try:
            response = self.client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                system=SYSTEM_PROMPT,
                output_config={"effort": "low"},
                # If a safety classifier declines, the API retries on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[
                    {"role": "user", "content": [*documents, {"type": "text", "text": question}]}
                ],
            )
        except anthropic.AuthenticationError as exc:
            raise GenerationError("The API key was rejected.") from exc
        except anthropic.RateLimitError as exc:
            raise GenerationError("The API rate limit was reached.") from exc
        except anthropic.APIStatusError as exc:
            raise GenerationError(f"The API returned an error ({exc.status_code}).") from exc
        except anthropic.APIConnectionError as exc:
            raise GenerationError("The API could not be reached.") from exc
        if response.stop_reason != "end_turn":
            raise GenerationError(f"The model stopped early ({response.stop_reason}).")

        blocks = [b for b in response.content if b.type == "text"]
        text = "".join(b.text for b in blocks).strip()
        if NO_ANSWER in text:
            return None
        cited = dict.fromkeys(c.document_index for b in blocks for c in b.citations or [])
        return Draft(text=text, used=[hits[i].section for i in cited])
