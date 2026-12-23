"""Chats, handoffs and statistics in SQLite. Messages are stored with personal data masked."""

import json
import sqlite3
import statistics
import threading
import uuid
from pathlib import Path

from .guardrails.personal_data import mask
from .handoff import Turn
from .models import HandoffSummary, Outcome, Reply, Stats

SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    chat_id TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    message TEXT NOT NULL,
    outcome TEXT NOT NULL,
    category TEXT,
    sources TEXT NOT NULL,
    handoff TEXT,
    latency_ms REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS messages_chat ON messages (chat_id);
CREATE TABLE IF NOT EXISTS handoffs (
    ticket TEXT PRIMARY KEY,
    chat_id TEXT NOT NULL UNIQUE,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    summary TEXT NOT NULL
);
"""


class Storage:
    def __init__(self, path: str) -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.executescript(SCHEMA)

    def _run(self, sql: str, *values: object) -> list[tuple]:
        with self._lock, self._db:
            return self._db.execute(sql, values).fetchall()

    def add(self, chat_id: str, message: str, reply: Reply) -> None:
        self._run(
            "INSERT INTO messages (chat_id, message, outcome, category, sources, handoff,"
            " latency_ms) VALUES (?, ?, ?, ?, ?, ?, ?)",
            chat_id,
            mask(message)[0],
            reply.outcome,
            reply.category,
            json.dumps([f"{s.title}: {s.heading}" for s in reply.sources]),
            reply.handoff.model_dump_json() if reply.handoff else None,
            reply.latency_ms,
        )

    def history(self, chat_id: str) -> list[Turn]:
        rows = self._run(
            "SELECT message, outcome, sources FROM messages WHERE chat_id = ? ORDER BY id", chat_id
        )
        return [
            Turn(message=m, outcome=Outcome(outcome), sources=json.loads(sources))
            for m, outcome, sources in rows
        ]

    def offered_summary(self, chat_id: str) -> HandoffSummary | None:
        """The summary of the latest handoff offer in this chat."""
        rows = self._run(
            "SELECT handoff FROM messages WHERE chat_id = ? AND handoff IS NOT NULL"
            " ORDER BY id DESC LIMIT 1",
            chat_id,
        )
        return HandoffSummary.model_validate_json(rows[0][0]) if rows else None

    def hand_off(self, chat_id: str, summary: HandoffSummary) -> str:
        """Create a ticket. A chat has one ticket; a second request updates it."""
        ticket = f"MK-{uuid.uuid4().hex[:8].upper()}"
        rows = self._run(
            "INSERT INTO handoffs (ticket, chat_id, summary) VALUES (?, ?, ?)"
            " ON CONFLICT (chat_id) DO UPDATE SET summary = excluded.summary RETURNING ticket",
            ticket,
            chat_id,
            summary.model_dump_json(),
        )
        return rows[0][0]

    def stats(self) -> Stats:
        """Totals only. Messages and tickets are never exposed through the API."""
        chats, messages, offered = self._run(
            "SELECT COUNT(DISTINCT chat_id), COUNT(*),"
            " COUNT(DISTINCT CASE WHEN handoff IS NOT NULL THEN chat_id END) FROM messages"
        )[0]
        handed_off = self._run("SELECT COUNT(*) FROM handoffs")[0][0]
        latencies = [row[0] for row in self._run("SELECT latency_ms FROM messages")]
        return Stats(
            chats=chats,
            messages=messages,
            chats_with_handoff_offer=offered,
            chats_handed_off=handed_off,
            handoff_rate=round(handed_off / chats, 3) if chats else 0.0,
            outcomes=dict(self._run("SELECT outcome, COUNT(*) FROM messages GROUP BY outcome")),
            refusals=dict(
                self._run(
                    "SELECT category, COUNT(*) FROM messages WHERE outcome = 'refused'"
                    " GROUP BY category"
                )
            ),
            median_latency_ms=round(statistics.median(latencies), 1) if latencies else 0.0,
        )
