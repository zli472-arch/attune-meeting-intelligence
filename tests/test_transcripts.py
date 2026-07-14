import pytest

from app.services.transcripts import TranscriptError, build_chunks, parse_transcript, timestamp_to_seconds

SAMPLE = """
[00:00] Maya Chen: We need to settle the rollout plan today.
[00:35] Theo Martin: The service is ready, but exports need one more test.
[01:12] Priya Nair: I will run the export suite by Wednesday.
[01:47] Maya Chen: Agreed. We will launch to ten partners on Thursday.
"""


def test_timestamp_parses_minute_and_hour_formats():
    assert timestamp_to_seconds("03:24") == 204
    assert timestamp_to_seconds("01:03:24") == 3804


def test_parser_preserves_speakers_timing_and_turn_order():
    turns = parse_transcript(SAMPLE)

    assert [turn.speaker for turn in turns] == ["Maya Chen", "Theo Martin", "Priya Nair", "Maya Chen"]
    assert turns[1].start_seconds == 35
    assert turns[1].end_seconds == 72
    assert turns[-1].ordinal == 3


def test_parser_rejects_unstructured_notes():
    with pytest.raises(TranscriptError, match="timestamped speaker turns"):
        parse_transcript("These are ordinary notes without speakers or timestamps.")


def test_chunking_overlaps_complete_speaker_turns():
    turns = parse_transcript(SAMPLE)
    chunks = build_chunks(turns, target_words=12, max_words=22, overlap_turns=1)

    assert len(chunks) >= 2
    last_line_first_chunk = chunks[0].content.splitlines()[-1]
    assert last_line_first_chunk in chunks[1].content
    assert all(
        "Maya Chen:" in chunk.content
        or "Theo Martin:" in chunk.content
        or "Priya Nair:" in chunk.content
        for chunk in chunks
    )
