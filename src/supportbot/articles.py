"""Step 1: load the help articles and split them by heading."""

import json
import re
from pathlib import Path

from langchain_text_splitters import MarkdownHeaderTextSplitter

from .config import ARTICLES, CUSTOMER_QUESTIONS
from .models import Section

SPLITTER = MarkdownHeaderTextSplitter([("#", "title"), ("##", "heading")])
FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def anchor(heading: str) -> str:
    """The same anchor that GitHub generates, so links work there too."""
    return re.sub(r"[^a-z0-9 -]", "", heading.lower()).strip().replace(" ", "-")


def read_article(path: Path) -> tuple[dict[str, str], str]:
    """Return the front matter and the Markdown body."""
    raw = path.read_text(encoding="utf-8")
    match = FRONT_MATTER.match(raw)
    if not match:
        raise ValueError(f"{path.name} has no front matter")
    pairs = (line.split(":", 1) for line in match[1].splitlines())
    return {key.strip(): value.strip() for key, value in pairs}, raw[match.end() :].strip()


def load_sections(help_url: str, folder: Path = ARTICLES) -> list[Section]:
    questions = json.loads(CUSTOMER_QUESTIONS.read_text(encoding="utf-8"))
    sections = []
    for path in sorted(folder.glob("*.md")):
        meta, body = read_article(path)
        for part in SPLITTER.split_text(body):
            heading = part.metadata["heading"]
            sections.append(
                Section(
                    slug=path.stem,
                    anchor=anchor(heading),
                    title=meta["title"],
                    heading=heading,
                    category=meta["category"],
                    url=help_url.format(slug=path.stem, anchor=anchor(heading)),
                    text=part.page_content.strip(),
                    questions=questions.get(f"{path.stem}#{anchor(heading)}", []),
                )
            )
    return sections
