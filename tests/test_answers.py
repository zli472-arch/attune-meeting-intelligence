import pytest

from app.config import Settings
from app.services.answers import AnswerService, _validate_citations
from app.services.retrieval import RetrievalResult


@pytest.mark.asyncio
async def test_low_confidence_answer_abstains_without_calling_a_provider():
    service = AnswerService(Settings(openai_api_key="would-not-be-used"))
    retrieval = RetrievalResult(sources=[], confidence=0.42, elapsed_ms=1, mode="vector")

    answer, generation_ms, provider = await service.answer("What is the catering budget?", retrieval)

    assert "couldn’t find enough evidence" in answer
    assert generation_ms == 0
    assert provider == "abstained"


def test_unknown_citations_are_replaced_with_an_available_source():
    answer = _validate_citations("The launch was approved [S9].", source_count=2)

    assert "[S9]" not in answer
    assert answer.endswith("[S1]")
