from __future__ import annotations

import re
from dataclasses import dataclass
from time import perf_counter

from app.db import Database
from app.services.embeddings import EmbeddingService, cosine_similarity, unpack_vector
from app.services.transcripts import format_timestamp

QUERY_TERMS = re.compile(r"[a-z0-9][a-z0-9'-]+", re.IGNORECASE)
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "did", "do", "for", "from", "how", "i",
    "in", "is", "it", "me", "of", "on", "or", "our", "the", "to", "was", "we", "what", "when",
    "where", "which", "who", "why", "with", "you",
}


@dataclass(frozen=True)
class Source:
    citation: str
    chunk_id: int
    speakers: str
    timestamp: str
    end_timestamp: str
    snippet: str
    context: str
    score: float

    def as_dict(self) -> dict[str, object]:
        return {
            "citation": self.citation,
            "chunk_id": self.chunk_id,
            "speakers": self.speakers,
            "timestamp": self.timestamp,
            "end_timestamp": self.end_timestamp,
            "snippet": self.snippet,
            "score": round(self.score, 4),
        }


@dataclass(frozen=True)
class RetrievalResult:
    sources: list[Source]
    confidence: float
    elapsed_ms: int
    mode: str


class HybridRetriever:
    def __init__(self, database: Database, embeddings: EmbeddingService, limit: int = 6):
        self.database = database
        self.embeddings = embeddings
        self.limit = limit

    async def search(self, meeting_id: str, query: str) -> RetrievalResult:
        started = perf_counter()
        with self.database.connect() as connection:
            meeting = connection.execute(
                "SELECT embedding_model FROM meetings WHERE id = ?", (meeting_id,)
            ).fetchone()
            if not meeting:
                raise LookupError("Meeting not found")
            rows = connection.execute(
                "SELECT * FROM chunks WHERE meeting_id = ? ORDER BY ordinal", (meeting_id,)
            ).fetchall()

            lexical_ids = self._lexical_ranking(connection, meeting_id, query)

        dimensions = len(rows[0]["embedding"]) // 4 if rows else None
        query_vector = await self.embeddings.embed_query(query, meeting["embedding_model"], dimensions)
        vector_ids: list[int] = []
        vector_scores: dict[int, float] = {}
        if query_vector:
            scored = [
                (row["id"], cosine_similarity(query_vector, unpack_vector(row["embedding"]))) for row in rows
            ]
            scored.sort(key=lambda item: item[1], reverse=True)
            vector_ids = [chunk_id for chunk_id, _ in scored[:12]]
            vector_scores = dict(scored)

        # Reciprocal-rank fusion is robust to the incomparable BM25 and cosine scales.
        fused: dict[int, float] = {}
        for rank, chunk_id in enumerate(lexical_ids):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + 0.55 / (60 + rank + 1)
        for rank, chunk_id in enumerate(vector_ids):
            fused[chunk_id] = fused.get(chunk_id, 0.0) + 0.45 / (60 + rank + 1)
        if not fused:
            fused = {row["id"]: 1 / (60 + index + 1) for index, row in enumerate(rows[: self.limit])}

        row_by_id = {row["id"]: row for row in rows}
        ranked = sorted(fused, key=fused.get, reverse=True)[: self.limit]
        max_fused = max(fused.values()) or 1.0
        sources = []
        for index, chunk_id in enumerate(ranked, 1):
            row = row_by_id[chunk_id]
            sources.append(
                Source(
                    citation=f"S{index}",
                    chunk_id=chunk_id,
                    speakers=row["speakers"],
                    timestamp=format_timestamp(row["start_seconds"]),
                    end_timestamp=format_timestamp(row["end_seconds"]),
                    snippet=_snippet(row["content"], query),
                    context=row["content"],
                    score=fused[chunk_id] / max_fused,
                )
            )

        query_terms = {term for term in _terms(query) if term not in STOPWORDS}
        evidence_terms = set(_terms(" ".join(source.snippet for source in sources[:3])))
        coverage = len(query_terms & evidence_terms) / max(1, len(query_terms))
        best_vector = max((vector_scores.get(chunk_id, 0.0) for chunk_id in ranked[:3]), default=0.0)
        confidence = min(0.96, 0.42 + 0.38 * coverage + 0.18 * max(0.0, best_vector))
        mode = "hybrid" if lexical_ids and vector_ids else "vector" if vector_ids else "lexical"
        return RetrievalResult(
            sources=sources,
            confidence=round(confidence, 2),
            elapsed_ms=round((perf_counter() - started) * 1000),
            mode=mode,
        )

    def _lexical_ranking(self, connection, meeting_id: str, query: str) -> list[int]:
        terms = [term for term in _terms(query) if term not in STOPWORDS][:12]
        if not terms:
            return []
        match_query = " OR ".join(f'"{term}"' for term in terms)
        try:
            results = connection.execute(
                """
                SELECT chunks.id, bm25(chunks_fts, 1.0, 0.25) AS rank
                FROM chunks_fts
                JOIN chunks ON chunks.id = chunks_fts.rowid
                WHERE chunks_fts MATCH ? AND chunks.meeting_id = ?
                ORDER BY rank
                LIMIT 12
                """,
                (match_query, meeting_id),
            ).fetchall()
            return [row["id"] for row in results]
        except Exception:
            return []


def _terms(value: str) -> list[str]:
    return [term.lower() for term in QUERY_TERMS.findall(value)]


def _snippet(content: str, query: str, limit: int = 260) -> str:
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    terms = set(_terms(query)) - STOPWORDS
    best = max(lines, key=lambda line: (len(terms & set(_terms(line))), len(line)), default=content)
    if len(best) <= limit:
        return best
    return best[: limit - 1].rsplit(" ", 1)[0] + "…"
