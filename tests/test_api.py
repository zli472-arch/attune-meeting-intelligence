import re
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app


@pytest.mark.asyncio
async def test_end_to_end_grounded_chat(tmp_path: Path):
    settings = Settings(database_path=tmp_path / "test.db")
    app = create_app(settings=settings, seed_demo=True)
    transport = httpx.ASGITransport(app=app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        meeting = (await client.get("/api/meetings")).json()["items"][0]
        response = await client.post(
            f"/api/meetings/{meeting['id']}/chat",
            json={"question": "What are the launch risks and blockers?", "history": []},
        )

        assert response.status_code == 200
        body = response.json()
        assert body["sources"]
        assert re.search(r"\[S\d+\]", body["answer"])
        assert body["retrieval_mode"] in {"hybrid", "vector", "lexical"}
        assert body["timing"]["total_ms"] >= 0

        transcript = await client.get(f"/api/meetings/{meeting['id']}/transcript")
        assert transcript.status_code == 200
        assert transcript.json()["items"][0]["speaker"]


@pytest.mark.asyncio
async def test_upload_validation(tmp_path: Path):
    settings = Settings(database_path=tmp_path / "test.db")
    app = create_app(settings=settings, seed_demo=False)
    transport = httpx.ASGITransport(app=app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        response = await client.post(
            "/api/meetings",
            files={"file": ("notes.pdf", b"not really a pdf", "application/pdf")},
        )
        assert response.status_code == 415


@pytest.mark.asyncio
async def test_metrics_are_exposed(tmp_path: Path):
    settings = Settings(database_path=tmp_path / "test.db")
    app = create_app(settings=settings, seed_demo=False)
    transport = httpx.ASGITransport(app=app)

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        await client.get("/api/health")
        metrics = await client.get("/metrics")

    assert "attune_http_requests_total" in metrics.text
