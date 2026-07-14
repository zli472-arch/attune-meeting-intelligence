from __future__ import annotations

import hashlib
import math
import re
import struct
from collections.abc import Sequence

import httpx

from app.config import Settings

LOCAL_MODEL = "local-hash-v1"
LOCAL_DIMENSIONS = 384
TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9'-]+", re.IGNORECASE)

SYNONYMS = {
    "ship": "launch",
    "shipping": "launch",
    "release": "launch",
    "deadline": "date",
    "timeline": "date",
    "owner": "assignee",
    "owns": "assignee",
    "responsible": "assignee",
    "blocker": "risk",
    "blocked": "risk",
    "problem": "risk",
    "issue": "risk",
    "agreed": "decision",
    "decided": "decision",
    "approve": "decision",
    "approved": "decision",
}


class EmbeddingError(RuntimeError):
    pass


class EmbeddingService:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def embed_documents(self, texts: Sequence[str]) -> tuple[str, list[list[float]]]:
        if self.settings.ai_enabled:
            try:
                return self.settings.embedding_model, await self._openai_embeddings(texts)
            except (httpx.HTTPError, KeyError, IndexError, EmbeddingError):
                # Ingestion remains usable during provider incidents. The stored model
                # records the fallback so future queries use the same vector space.
                pass
        return LOCAL_MODEL, [local_embedding(text) for text in texts]

    async def embed_query(
        self, text: str, model: str, dimensions: int | None = None
    ) -> list[float] | None:
        if model == LOCAL_MODEL:
            return local_embedding(text)
        if not self.settings.ai_enabled:
            return None
        try:
            vectors = await self._openai_embeddings([text], model=model, dimensions=dimensions)
            return vectors[0]
        except (httpx.HTTPError, KeyError, IndexError, EmbeddingError):
            return None

    async def _openai_embeddings(
        self,
        texts: Sequence[str],
        model: str | None = None,
        dimensions: int | None = None,
    ) -> list[list[float]]:
        if not self.settings.openai_api_key:
            raise EmbeddingError("OpenAI API key is not configured")
        vectors: list[list[float]] = []
        async with httpx.AsyncClient(timeout=30) as client:
            for offset in range(0, len(texts), 64):
                batch = list(texts[offset : offset + 64])
                payload = {
                    "model": model or self.settings.embedding_model,
                    "input": batch,
                    "dimensions": dimensions or self.settings.embedding_dimensions,
                    "encoding_format": "float",
                }
                response = await client.post(
                    f"{self.settings.openai_base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self.settings.openai_api_key}"},
                    json=payload,
                )
                response.raise_for_status()
                ordered = sorted(response.json()["data"], key=lambda item: item["index"])
                if len(ordered) != len(batch):
                    raise EmbeddingError("Embedding provider returned an unexpected vector count")
                vectors.extend(item["embedding"] for item in ordered)
        return vectors


def local_embedding(text: str, dimensions: int = LOCAL_DIMENSIONS) -> list[float]:
    """Feature-hashed token and bigram vectors for an offline, deterministic demo."""
    raw_tokens = [token.lower() for token in TOKEN_RE.findall(text)]
    tokens = [SYNONYMS.get(token, token) for token in raw_tokens]
    features = tokens + [f"{a}::{b}" for a, b in zip(tokens, tokens[1:], strict=False)]
    vector = [0.0] * dimensions
    for feature in features:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "little") % dimensions
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[bucket] += sign
    magnitude = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / magnitude for value in vector]


def pack_vector(vector: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(value: bytes) -> tuple[float, ...]:
    return struct.unpack(f"<{len(value) // 4}f", value)


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=False))
