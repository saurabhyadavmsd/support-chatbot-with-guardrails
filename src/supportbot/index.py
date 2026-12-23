"""Step 2: embed the sections, store them in Chroma and search them."""

import difflib
import threading
import uuid
from functools import lru_cache

import chromadb
from chromadb.api import ClientAPI
from chromadb.config import Settings as ChromaSettings
from rank_bm25 import BM25Okapi

from .embeddings import Embedder
from .models import Hit, Section
from .text import stems, words

# How much each kind of similarity counts in the ranking.
WEIGHTS = {"text": 1, "heading": 1, "question": 3}
KEYWORD_WEIGHT = 0.1

_client_lock = threading.Lock()


def get_client() -> ClientAPI:
    """One Chroma client per process: creating two at the same moment can crash."""
    with _client_lock:
        return _create_client()


@lru_cache(maxsize=1)
def _create_client() -> ClientAPI:
    return chromadb.EphemeralClient(ChromaSettings(anonymized_telemetry=False))


def weighted_mean(similarity: dict[str, float]) -> float:
    total = sum(WEIGHTS[kind] for kind in similarity)
    return sum(WEIGHTS[kind] * value for kind, value in similarity.items()) / total


class HelpIndex:
    """Vector search in Chroma plus BM25 keyword search over the help sections."""

    def __init__(self, embedder: Embedder, sections: list[Section]) -> None:
        self.embedder = embedder
        self.sections = {s.id: s for s in sections}
        # Customers rarely use the words of an article, so three things are indexed: the text,
        # the heading, and examples of how customers ask about the section.
        texts = [f"{s.title}. {s.heading}. {s.text}" for s in sections]
        rows = [(s, "text", text) for s, text in zip(sections, texts, strict=True)]
        rows += [(s, "heading", f"{s.title}: {s.heading}") for s in sections]
        rows += [(s, "question", q) for s in sections for q in s.questions]
        self._collection = get_client().create_collection(
            f"help-{uuid.uuid4().hex}",
            configuration={"hnsw": {"space": "cosine", "ef_search": 1000}},
            embedding_function=None,
        )
        self._collection.add(
            ids=[str(i) for i in range(len(rows))],
            documents=[text for _, _, text in rows],
            metadatas=[
                {"section": s.id, "kind": kind, "title": s.title, "url": s.url}
                for s, kind, _ in rows
            ],
            embeddings=embedder.embed([text for _, _, text in rows]),
        )
        full = [" ".join([text, *s.questions]) for s, text in zip(sections, texts, strict=True)]
        self._bm25 = BM25Okapi([stems(text) for text in full])
        self._section_words = {
            s.id: sorted(set(words(text))) for s, text in zip(sections, full, strict=True)
        }
        self.vocabulary = {w for found in self._section_words.values() for w in found}

    def correct_spelling(self, text: str) -> str:
        """Replace unknown words that look like a word from the help center."""
        out = []
        for token in text.split():
            word = token.strip(".,!?;:\"'()").lower()
            if len(word) >= 5 and word.isalpha() and word not in self.vocabulary:
                close = difflib.get_close_matches(word, self.vocabulary, n=1, cutoff=0.85)
                token = close[0] if close else token
            out.append(token)
        return " ".join(out)

    def search(self, question: str, k: int) -> list[Hit]:
        """Return the k best sections.

        The ranking uses the weighted mean similarity to the text, the heading and the closest
        example question, plus a small bonus for shared words. The score of a hit is the best of the
        three similarities.
        """
        found = self._collection.query(
            query_embeddings=self.embedder.embed([question]),
            n_results=self._collection.count(),
            include=["distances", "metadatas"],
        )
        best: dict[str, dict[str, float]] = {id_: {} for id_ in self.sections}
        for meta, distance in zip(found["metadatas"][0], found["distances"][0], strict=True):
            kinds = best[meta["section"]]
            kinds[meta["kind"]] = max(kinds.get(meta["kind"], -1.0), 1 - distance)

        keyword = self._bm25.get_scores(stems(question))
        keyword = keyword / max(float(keyword.max()), 1.0)
        rank = {
            id_: weighted_mean(best[id_]) + KEYWORD_WEIGHT * float(bonus)
            for id_, bonus in zip(self.sections, keyword, strict=True)
        }
        top = sorted(rank, key=rank.get, reverse=True)[:k]
        return [Hit(section=self.sections[i], score=max(best[i].values())) for i in top]

    def unknown_words(self, question: str, section: Section, limit: float) -> list[str]:
        """Words of the question that nothing in the section resembles.

        "Is the kettle dishwasher safe?" is close to every kettle article, but no article
        mentions dishwashers. That is a sign that the answer is missing.
        """
        known = {s for w in self.vocabulary for s in stems(w)}
        asked = [w for w in dict.fromkeys(words(question)) if not set(stems(w)) & known]
        if not asked:
            return []
        section_words = self._section_words[section.id]
        similar = self.embedder.embed(asked) @ self.embedder.embed(section_words).T
        return [w for w, row in zip(asked, similar, strict=True) if row.max() < limit]
