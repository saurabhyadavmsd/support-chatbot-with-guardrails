"""The FastAPI app: chat API, handoff, statistics, and the help center itself.

uvicorn supportbot.api:app --app-dir src
"""

from contextlib import asynccontextmanager
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Annotated

import markdown
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

from .articles import anchor, read_article
from .config import ARTICLES, COMPANY
from .models import ChatRequest, ChatResponse, HandoffRequest, HandoffResponse, Stats
from .service import SupportService, UnknownChat

STATIC = Path(__file__).parent / "static"


@lru_cache(maxsize=1)
def get_service() -> SupportService:
    return SupportService()


Service = Annotated[SupportService, Depends(get_service)]


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Load the model before the first customer arrives, unless a test replaced the service.
    if get_service not in app.dependency_overrides:
        get_service()
    yield


app = FastAPI(title=f"{COMPANY} support chatbot", version="1.0.0", lifespan=lifespan)


@app.post("/api/chat")
def chat(request: ChatRequest, service: Service) -> ChatResponse:
    """Answer one message. Send the returned chat_id with the next message."""
    return service.chat(request.message, request.chat_id)


@app.post("/api/handoff")
def handoff(request: HandoffRequest, service: Service) -> HandoffResponse:
    """Accept the handoff that the bot offered in this chat."""
    try:
        return service.hand_off(request.chat_id)
    except UnknownChat as exc:
        raise HTTPException(404, "This chat has no handoff offer.") from exc


@app.get("/api/stats")
def stats(service: Service) -> Stats:
    """Totals only: no messages and no tickets."""
    return service.stats()


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/", include_in_schema=False)
def home() -> FileResponse:
    return FileResponse(STATIC / "index.html")


def page(title: str, body: str) -> HTMLResponse:
    template = (STATIC / "help.html").read_text(encoding="utf-8")
    return HTMLResponse(template.replace("{{title}}", escape(title)).replace("{{body}}", body))


@app.get("/help", include_in_schema=False)
def help_index() -> HTMLResponse:
    groups: dict[str, list[str]] = {}
    for path in sorted(ARTICLES.glob("*.md")):
        meta, _ = read_article(path)
        link = f'<li><a href="/help/{path.stem}">{escape(meta["title"])}</a></li>'
        groups.setdefault(meta["category"], []).append(link)
    body = "".join(f"<h2>{escape(g)}</h2><ul>{''.join(items)}</ul>" for g, items in groups.items())
    return page("Help center", f"<h1>Help center</h1>{body}")


@app.get("/help/{slug}", include_in_schema=False)
def help_article(slug: str) -> HTMLResponse:
    # Compare with the known names instead of building a path from user input.
    path = next((p for p in ARTICLES.glob("*.md") if p.stem == slug), None)
    if path is None:
        raise HTTPException(404, "There is no such article.")
    meta, body = read_article(path)
    html = markdown.markdown(
        body,
        extensions=["toc", "sane_lists"],
        extension_configs={"toc": {"slugify": lambda text, _: anchor(text)}},
    )
    return page(meta["title"], html)
