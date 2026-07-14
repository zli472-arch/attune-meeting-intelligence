from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone

from app.db import Database
from app.services.embeddings import EmbeddingService, pack_vector
from app.services.insights import derive_insights
from app.services.transcripts import Turn, build_chunks, infer_title, parse_transcript


class MeetingService:
    def __init__(self, database: Database, embeddings: EmbeddingService):
        self.database = database
        self.embeddings = embeddings

    async def ingest(
        self,
        raw: str,
        source_name: str,
        title: str | None = None,
        meeting_date: str | None = None,
    ) -> dict[str, object]:
        turns = parse_transcript(raw)
        chunks = build_chunks(turns)
        embedding_model, vectors = await self.embeddings.embed_documents([chunk.content for chunk in chunks])
        meeting_id = uuid.uuid4().hex[:12]
        created_at = datetime.now(timezone.utc).isoformat()
        meeting_date = _valid_date(meeting_date) or date.today().isoformat()
        duration_seconds = max((turn.end_seconds or turn.start_seconds for turn in turns), default=0)
        word_count = sum(len(turn.content.split()) for turn in turns)

        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO meetings (
                    id, title, meeting_date, source_name, duration_seconds, word_count,
                    turn_count, chunk_count, embedding_model, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meeting_id,
                    (title or infer_title(source_name)).strip()[:120],
                    meeting_date,
                    source_name[:180],
                    duration_seconds,
                    word_count,
                    len(turns),
                    len(chunks),
                    embedding_model,
                    created_at,
                ),
            )
            connection.executemany(
                """
                INSERT INTO turns (meeting_id, ordinal, speaker, start_seconds, end_seconds, content)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        meeting_id,
                        turn.ordinal,
                        turn.speaker,
                        turn.start_seconds,
                        turn.end_seconds,
                        turn.content,
                    )
                    for turn in turns
                ],
            )
            connection.executemany(
                """
                INSERT INTO chunks (
                    meeting_id, ordinal, speakers, start_seconds, end_seconds, content,
                    word_count, embedding_model, embedding
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        meeting_id,
                        chunk.ordinal,
                        ", ".join(chunk.speakers),
                        chunk.start_seconds,
                        chunk.end_seconds,
                        chunk.content,
                        chunk.word_count,
                        embedding_model,
                        pack_vector(vector),
                    )
                    for chunk, vector in zip(chunks, vectors, strict=False)
                ],
            )
        return self.get(meeting_id)

    def list(self) -> list[dict[str, object]]:
        with self.database.connect() as connection:
            meetings = connection.execute(
                "SELECT * FROM meetings ORDER BY meeting_date DESC, created_at DESC"
            ).fetchall()
            result = []
            for row in meetings:
                speakers = connection.execute(
                    "SELECT DISTINCT speaker FROM turns WHERE meeting_id = ? ORDER BY ordinal LIMIT 6",
                    (row["id"],),
                ).fetchall()
                item = _meeting_dict(row)
                item["speakers"] = [speaker["speaker"] for speaker in speakers]
                result.append(item)
            return result

    def get(self, meeting_id: str) -> dict[str, object]:
        with self.database.connect() as connection:
            row = connection.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()
            if not row:
                raise LookupError("Meeting not found")
            speakers = connection.execute(
                "SELECT DISTINCT speaker FROM turns WHERE meeting_id = ? ORDER BY ordinal",
                (meeting_id,),
            ).fetchall()
        result = _meeting_dict(row)
        result["speakers"] = [speaker["speaker"] for speaker in speakers]
        return result

    def transcript(self, meeting_id: str) -> list[dict[str, object]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM turns WHERE meeting_id = ? ORDER BY ordinal", (meeting_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def insights(self, meeting_id: str) -> dict[str, object]:
        turns = [Turn(**_turn_kwargs(row)) for row in self.transcript(meeting_id)]
        if not turns:
            raise LookupError("Meeting not found")
        return derive_insights(turns)

    def messages(self, meeting_id: str) -> list[dict[str, object]]:
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM messages WHERE meeting_id = ? ORDER BY created_at", (meeting_id,)
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["sources"] = json.loads(item.pop("sources_json") or "[]")
            result.append(item)
        return result

    def save_message(
        self,
        meeting_id: str,
        role: str,
        content: str,
        sources: list[dict[str, object]] | None = None,
        confidence: float | None = None,
        latency_ms: int | None = None,
    ) -> str:
        message_id = uuid.uuid4().hex[:16]
        with self.database.connect() as connection:
            connection.execute(
                """
                INSERT INTO messages (
                    id, meeting_id, role, content, sources_json, confidence, latency_ms, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    meeting_id,
                    role,
                    content,
                    json.dumps(sources or []),
                    confidence,
                    latency_ms,
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
        return message_id

    def clear_messages(self, meeting_id: str) -> None:
        with self.database.connect() as connection:
            connection.execute("DELETE FROM messages WHERE meeting_id = ?", (meeting_id,))

    def delete(self, meeting_id: str) -> None:
        with self.database.connect() as connection:
            cursor = connection.execute("DELETE FROM meetings WHERE id = ?", (meeting_id,))
            if cursor.rowcount == 0:
                raise LookupError("Meeting not found")


def _valid_date(value: str | None) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError:
        return None


def _meeting_dict(row) -> dict[str, object]:
    item = dict(row)
    item["duration_label"] = _duration_label(item["duration_seconds"])
    item["relative_date"] = _relative_date(item["meeting_date"])
    item["status"] = "indexed"
    item["retrieval"] = "hybrid" if item["embedding_model"] else "lexical"
    return item


def _duration_label(seconds: int) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes >= 60:
        hours, remainder = divmod(minutes, 60)
        return f"{hours}h {remainder}m" if remainder else f"{hours}h"
    return f"{minutes} min"


def _relative_date(value: str) -> str:
    parsed = date.fromisoformat(value)
    delta = (date.today() - parsed).days
    if delta == 0:
        return "Today"
    if delta == 1:
        return "Yesterday"
    if 1 < delta < 7:
        return parsed.strftime("%A")
    return parsed.strftime("%b %d")


def _turn_kwargs(row: dict[str, object]) -> dict[str, object]:
    return {
        "ordinal": row["ordinal"],
        "speaker": row["speaker"],
        "start_seconds": row["start_seconds"],
        "end_seconds": row["end_seconds"],
        "content": row["content"],
    }
