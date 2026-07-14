import pytest

from app.services.embeddings import cosine_similarity, local_embedding, pack_vector, unpack_vector


def test_local_embeddings_are_deterministic_and_normalized():
    first = local_embedding("export reliability launch risk")
    second = local_embedding("export reliability launch risk")

    assert first == second
    assert sum(value * value for value in first) == pytest.approx(1.0)


def test_synonym_normalization_improves_related_query_similarity():
    document = local_embedding("Theo will ship the patch before the release")
    related = local_embedding("Who owns the launch patch?")
    unrelated = local_embedding("Customer interview notification preferences")

    assert cosine_similarity(document, related) > cosine_similarity(document, unrelated)


def test_vector_blob_round_trip():
    original = local_embedding("round trip")
    restored = unpack_vector(pack_vector(original))

    assert restored == pytest.approx(original, rel=1e-6)
