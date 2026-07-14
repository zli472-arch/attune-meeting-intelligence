from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from app.services.transcripts import Turn, format_timestamp

ACTION_MARKERS = re.compile(
    r"\b(I(?:'ll| will| can)|we(?:'ll| will| need to)|action item|follow up|"
    r"send|prepare|share|update|draft|schedule|confirm)\b",
    re.IGNORECASE,
)
DECISION_MARKERS = re.compile(
    r"\b(decided|agreed|approved|decision|go with|moving forward with|"
    r"we(?:'ll| will) (?:ship|launch|use)|let's (?:ship|launch|use|keep))\b",
    re.IGNORECASE,
)
RISK_MARKERS = re.compile(
    r"\b(risk|blocker|blocked|concern|slip|delay|dependency|issue|uncertain|failure)\b",
    re.IGNORECASE,
)
DUE_DATE = re.compile(
    r"\b(by|before|on)\s+(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
    r"tomorrow|today|next week|end of (?:day|week)|EOD|\w+ \d{1,2})\b",
    re.IGNORECASE,
)
WORDS = re.compile(r"[a-z][a-z-]{2,}", re.IGNORECASE)
STOPWORDS = {
    "the", "and", "that", "this", "with", "from", "have", "will", "would", "about", "there",
    "they", "their", "were", "been", "into", "just", "what", "when", "where", "which", "your",
    "need", "okay", "really", "think", "going", "could", "should", "because", "meeting", "thanks",
}


@dataclass(frozen=True)
class Insight:
    text: str
    speaker: str
    timestamp: str
    due: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "text": self.text,
            "speaker": self.speaker,
            "timestamp": self.timestamp,
            "due": self.due,
        }


def derive_insights(turns: Iterable[Turn]) -> dict[str, object]:
    turns = list(turns)
    actions = _extract(turns, ACTION_MARKERS, include_due=True, limit=6)
    decisions = _extract(turns, DECISION_MARKERS, limit=5)
    risks = _extract(turns, RISK_MARKERS, limit=4, skip_agenda=True)
    topics = _topics(turns)
    summary = _summary(turns, decisions, risks)
    return {
        "summary": summary,
        "actions": [item.as_dict() for item in actions],
        "decisions": [item.as_dict() for item in decisions],
        "risks": [item.as_dict() for item in risks],
        "topics": topics,
    }


def _extract(
    turns: list[Turn],
    pattern: re.Pattern[str],
    include_due: bool = False,
    limit: int = 5,
    skip_agenda: bool = False,
) -> list[Insight]:
    results: list[Insight] = []
    seen: set[str] = set()
    for turn in turns:
        if not pattern.search(turn.content):
            continue
        clean = turn.content.strip()
        if skip_agenda and re.search(r"\b(goal today|leave with|agenda)\b", clean, re.IGNORECASE):
            continue
        fingerprint = re.sub(r"\W+", " ", clean.lower())[:80]
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        due_match = DUE_DATE.search(clean) if include_due else None
        results.append(
            Insight(
                text=clean,
                speaker=turn.speaker,
                timestamp=format_timestamp(turn.start_seconds),
                due=due_match.group(0) if due_match else None,
            )
        )
        if len(results) >= limit:
            break
    return results


def _topics(turns: list[Turn], limit: int = 6) -> list[str]:
    counter: Counter[str] = Counter()
    for turn in turns:
        for word in WORDS.findall(turn.content.lower()):
            if word not in STOPWORDS:
                counter[word] += 1
    return [word.title() for word, count in counter.most_common(limit) if count > 1]


def _summary(turns: list[Turn], decisions: list[Insight], risks: list[Insight]) -> str:
    if decisions:
        first = decisions[0].text.rstrip(".")
        first = re.sub(
            r"^(?:agreed[,.]?\s*)?(?:the\s+)?(?:decision is|we decided|we agreed)\s*",
            "",
            first,
            flags=re.IGNORECASE,
        )
        if risks:
            aligned = first[0].lower() + first[1:]
            risk_sentences = re.split(r"(?<=[.!?])\s+", risks[0].text)
            risk_text = next(
                (sentence for sentence in risk_sentences if RISK_MARKERS.search(sentence)),
                risks[0].text,
            )
            watch_out = risk_text[0].lower() + risk_text[1:]
            return f"The group aligned on {aligned}. The main watch-out: {watch_out}"
        return f"The group aligned on {first[0].lower() + first[1:]}."
    substantive = sorted(turns, key=lambda turn: len(turn.content), reverse=True)[:2]
    if not substantive:
        return "No summary is available yet."
    return " ".join(turn.content for turn in substantive)[:480]
