from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

TIMESTAMP = r"(?P<time>\d{1,2}:\d{2}(?::\d{2})?)"
LINE_PATTERNS = (
    re.compile(rf"^\s*\[{TIMESTAMP}\]\s*(?P<speaker>[^:—-]{{1,60}}?)\s*(?::|—|-)\s*(?P<text>.+)$"),
    re.compile(rf"^\s*{TIMESTAMP}\s+(?P<speaker>[^:—]{{1,60}}?)\s*(?::|—)\s*(?P<text>.+)$"),
)


@dataclass(frozen=True)
class Turn:
    ordinal: int
    speaker: str
    start_seconds: int
    end_seconds: int | None
    content: str


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    speakers: tuple[str, ...]
    start_seconds: int
    end_seconds: int | None
    content: str
    word_count: int


class TranscriptError(ValueError):
    pass


def timestamp_to_seconds(value: str) -> int:
    parts = [int(part) for part in value.split(":")]
    if len(parts) == 2:
        minutes, seconds = parts
        return minutes * 60 + seconds
    hours, minutes, seconds = parts
    return hours * 3600 + minutes * 60 + seconds


def format_timestamp(seconds: int | None) -> str:
    total = max(0, seconds or 0)
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def parse_transcript(raw: str) -> list[Turn]:
    raw = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        raise TranscriptError("The transcript is empty.")

    turns: list[Turn] = []
    continuation: list[str] = []

    def flush_continuation() -> None:
        nonlocal continuation
        if turns and continuation:
            previous = turns[-1]
            turns[-1] = Turn(
                previous.ordinal,
                previous.speaker,
                previous.start_seconds,
                previous.end_seconds,
                " ".join([previous.content, *continuation]).strip(),
            )
        continuation = []

    lines = raw.split("\n")
    index = 0
    while index < len(lines):
        line = lines[index].strip()
        index += 1
        if not line or line == "WEBVTT" or line.isdigit():
            continue

        # A small WebVTT adapter: timestamp range followed by "Speaker: text".
        if "-->" in line:
            start_text, end_text = [part.strip().split(".")[0] for part in line.split("-->", 1)]
            if index < len(lines):
                cue = lines[index].strip()
                index += 1
                cue_match = re.match(r"(?P<speaker>[^:]{1,60}):\s*(?P<text>.+)", cue)
                if cue_match:
                    flush_continuation()
                    turns.append(
                        Turn(
                            len(turns),
                            _clean_speaker(cue_match.group("speaker")),
                            timestamp_to_seconds(start_text),
                            timestamp_to_seconds(end_text),
                            _clean_text(cue_match.group("text")),
                        )
                    )
            continue

        match = next((pattern.match(line) for pattern in LINE_PATTERNS if pattern.match(line)), None)
        if match:
            flush_continuation()
            turns.append(
                Turn(
                    len(turns),
                    _clean_speaker(match.group("speaker")),
                    timestamp_to_seconds(match.group("time")),
                    None,
                    _clean_text(match.group("text")),
                )
            )
        elif turns:
            continuation.append(line)

    flush_continuation()
    if len(turns) < 2:
        raise TranscriptError(
            "I could not find enough timestamped speaker turns. Try lines like '[03:24] Alex: Update'."
        )

    normalized: list[Turn] = []
    for position, turn in enumerate(turns):
        next_start = turns[position + 1].start_seconds if position + 1 < len(turns) else None
        end = turn.end_seconds or next_start
        normalized.append(Turn(position, turn.speaker, turn.start_seconds, end, turn.content))
    return normalized


def build_chunks(
    turns: list[Turn],
    target_words: int = 150,
    max_words: int = 230,
    overlap_turns: int = 1,
) -> list[Chunk]:
    """Create turn-aware windows; overlap never cuts through a speaker turn."""
    if not turns:
        return []
    chunks: list[Chunk] = []
    cursor = 0
    while cursor < len(turns):
        window: list[Turn] = []
        count = 0
        scan = cursor
        while scan < len(turns):
            candidate = turns[scan]
            candidate_words = len(candidate.content.split()) + 2
            if window and count + candidate_words > max_words:
                break
            window.append(candidate)
            count += candidate_words
            scan += 1
            if count >= target_words:
                break

        speakers = tuple(dict.fromkeys(turn.speaker for turn in window))
        content = "\n".join(
            f"[{format_timestamp(turn.start_seconds)}] {turn.speaker}: {turn.content}" for turn in window
        )
        chunks.append(
            Chunk(
                ordinal=len(chunks),
                speakers=speakers,
                start_seconds=window[0].start_seconds,
                end_seconds=window[-1].end_seconds,
                content=content,
                word_count=len(content.split()),
            )
        )
        if scan >= len(turns):
            break
        cursor = max(cursor + 1, scan - overlap_turns)
    return chunks


def infer_title(filename: str) -> str:
    stem = Path(filename).stem.replace("_", " ").replace("-", " ")
    return " ".join(word.capitalize() for word in stem.split()) or "Untitled meeting"


def _clean_speaker(value: str) -> str:
    return " ".join(value.strip().split())[:60]


def _clean_text(value: str) -> str:
    return " ".join(value.strip().split())
