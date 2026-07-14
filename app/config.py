from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    app_name: str = "Attune"
    environment: str = "development"
    database_path: Path = Path(".data/attune.db")
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-5.6-terra"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 512
    max_upload_bytes: int = 2_000_000
    retrieval_limit: int = 6
    log_level: str = "INFO"

    @property
    def ai_enabled(self) -> bool:
        return bool(self.openai_api_key)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings(
        environment=os.getenv("ATTUNE_ENV", "development"),
        database_path=Path(os.getenv("ATTUNE_DATABASE_PATH", ".data/attune.db")),
        openai_api_key=os.getenv("OPENAI_API_KEY") or None,
        openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
        llm_model=os.getenv("ATTUNE_LLM_MODEL", "gpt-5.6-terra"),
        embedding_model=os.getenv("ATTUNE_EMBEDDING_MODEL", "text-embedding-3-small"),
        embedding_dimensions=int(os.getenv("ATTUNE_EMBEDDING_DIMENSIONS", "512")),
        max_upload_bytes=int(os.getenv("ATTUNE_MAX_UPLOAD_BYTES", "2000000")),
        retrieval_limit=int(os.getenv("ATTUNE_RETRIEVAL_LIMIT", "6")),
        log_level=os.getenv("ATTUNE_LOG_LEVEL", "INFO"),
    )
