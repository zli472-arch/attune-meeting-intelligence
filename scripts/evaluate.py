#!/usr/bin/env python3
"""Small, deterministic retrieval regression suite for the bundled meetings."""

from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path
from statistics import median

from app.config import Settings
from app.db import Database
from app.services.embeddings import EmbeddingService
from app.services.meetings import MeetingService
from app.services.retrieval import HybridRetriever

ROOT = Path(__file__).parents[1]
CASES = [
    ("atlas_launch.txt", "What is the rollout plan and launch date?", ("thursday", "monday")),
    ("atlas_launch.txt", "Who owns the export QA rerun?", ("priya", "fifty")),
    ("atlas_launch.txt", "What would stop the rollout?", ("data-integrity", "two percent")),
    ("growth_review.txt", "Why did activation fall?", ("mobile", "selector")),
    ("research_playback.txt", "What notification risk did customers raise?", ("fatigue", "email")),
]


async def main() -> None:
    with tempfile.TemporaryDirectory(prefix="attune-eval-") as directory:
        settings = Settings(database_path=Path(directory) / "eval.db")
        database = Database(settings)
        database.initialize()
        embeddings = EmbeddingService(settings)
        meetings = MeetingService(database, embeddings)
        retriever = HybridRetriever(database, embeddings)
        ids: dict[str, str] = {}

        for filename in {case[0] for case in CASES}:
            raw = (ROOT / "app" / "data" / filename).read_text(encoding="utf-8")
            meeting = await meetings.ingest(raw, filename)
            ids[filename] = str(meeting["id"])

        results = []
        latencies = []
        for filename, question, expected in CASES:
            result = await retriever.search(ids[filename], question)
            evidence = " ".join(source.context for source in result.sources[:3]).lower()
            hit = all(term in evidence for term in expected)
            latencies.append(result.elapsed_ms)
            results.append(
                {
                    "question": question,
                    "hit@3": hit,
                    "expected": list(expected),
                    "retrieval_ms": result.elapsed_ms,
                }
            )

        ordered = sorted(latencies)
        p95_index = min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))
        report = {
            "cases": len(results),
            "hit_rate_at_3": sum(item["hit@3"] for item in results) / len(results),
            "latency_ms": {"median": median(latencies), "p95": ordered[p95_index]},
            "results": results,
        }
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
