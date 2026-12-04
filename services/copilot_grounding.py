"""The Copilot's grounding check: every answer sentence must cite a stored record, or say
"not found". Enforced here in code, not left to the prompt.

- The answer text is split into sentences (one per line is asked for; several sentences on a
  line are split too, without breaking on initials or abbreviations such as "c." or "p.").
- Citation markers are ``[E14]`` (evidence), ``[C7]`` (claim) and ``[Q3]`` (a quote in a research brief); ``[E3, E5]`` and ``[E3][C7]``
  also work. A marker placed after the full stop ("… 1852. [E3]") belongs to that sentence.
- A sentence is kept when it cites at least one record that was actually given to the model
  this turn. Markers for other ids are dropped (the model may not invent records). A sentence
  beginning "Not found" is kept without a citation. Every other sentence is removed.

``SentenceStream`` applies the same split to streamed text, releasing a sentence only once the
next one has begun, so a citation that arrives just after the full stop is never missed.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

CITED, NOT_FOUND, REMOVED = "cited", "not_found", "removed"

_GROUP = re.compile(r"\[\s*[ECQ]\s*\d+(?:\s*[,;]\s*(?:[ECQ]\s*)?\d+)*\s*\]", re.IGNORECASE)
_LEADING_GROUPS = re.compile(r"^(?:\s*\[\s*[ECQ]\s*\d+(?:\s*[,;]\s*(?:[ECQ]\s*)?\d+)*\s*\])+", re.IGNORECASE)
_MARKER = re.compile(r"([ECQ])?\s*(\d+)", re.IGNORECASE)
_BOUNDARY = re.compile(r"[.!?]+[\"”’')\]]*(?=\s)")
_WORD_BEFORE = re.compile(r"([A-Za-z.]+)$")
_LIST_MARKER = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
# Words that end with a full stop without ending a sentence (lowercase, no trailing stop).
# "etc" is deliberately absent: it usually ends a sentence, and a missed split would let one
# sentence's citation cover another.
ABBREVIATIONS = frozenset({
    "c", "ca", "cf", "dr", "mr", "mrs", "ms", "st", "vol", "vols", "no", "nos", "p", "pp", "fig", "ed",
    "eds", "e.g", "i.e", "vs", "approx", "jr", "sr", "col", "gen", "lt", "capt", "rev", "fol", "ff", "ch",
})
NOT_FOUND_START = "not found"


@dataclass(frozen=True)
class Sentence:
    text: str                    # without citation markers
    citations: tuple[str, ...]   # valid record keys, e.g. ("E14", "C7"), in order of first use
    status: str                  # cited | not_found | removed
    invented: tuple[str, ...] = ()  # markers for records that were not given this turn

    def as_dict(self) -> dict:
        return {"text": self.text, "citations": list(self.citations), "status": self.status}


def citation_keys(text: str) -> list[str]:
    """Record keys cited in ``text``, in order, without duplicates ("E14", "C7")."""
    keys: list[str] = []
    for group in _GROUP.finditer(text):
        letter = None
        for m in _MARKER.finditer(group.group(0)):
            letter = (m.group(1) or letter or "").upper()
            key = f"{letter}{int(m.group(2))}"
            if letter and key not in keys:
                keys.append(key)
    return keys


def _split_line(line: str) -> list[str]:
    pieces, start = [], 0
    for m in _BOUNDARY.finditer(line):
        if m.group(0)[0] == ".":
            word = _WORD_BEFORE.search(line[start:m.start()])
            w = word.group(1).lower().rstrip(".") if word else ""
            if w in ABBREVIATIONS or (len(w) == 1 and w.isalpha()):  # "c. 1850", "J. Smith"
                continue
        pieces.append(line[start:m.end()])
        start = m.end()
    pieces.append(line[start:])
    return [p for p in pieces if p.strip()]


def split_units(text: str) -> list[str]:
    """Sentences, each with its own citation markers (markers after a full stop move back)."""
    units: list[str] = []
    for raw in text.split("\n"):
        line = _LIST_MARKER.sub("", raw.replace("**", ""))
        for piece in _split_line(line):
            lead = _LEADING_GROUPS.match(piece)
            if lead and units:
                units[-1] = units[-1].rstrip() + " " + lead.group(0).strip()
                piece = piece[lead.end():]
            if piece.strip():
                units.append(piece.strip())
    return units


def check(unit: str, allowed: set[str]) -> Sentence | None:
    """Judge one sentence. None for a fragment with no words (e.g. a stray marker)."""
    keys = citation_keys(unit)
    text = _GROUP.sub("", unit)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    text = " ".join(text.split())
    if not re.search(r"\w", text):
        return None
    valid = tuple(k for k in keys if k in allowed)
    invented = tuple(k for k in keys if k not in allowed)
    if text.lstrip("\"“'‘( ").lower().startswith(NOT_FOUND_START):
        return Sentence(text, valid, NOT_FOUND, invented)
    return Sentence(text, valid, CITED if valid else REMOVED, invented)


def ground(text: str, allowed: Iterable[str]) -> list[Sentence]:
    allowed = set(allowed)
    return [s for s in (check(u, allowed) for u in split_units(text)) if s is not None]


class SentenceStream:
    """Feeds streamed text; returns sentences once they are complete (the next has begun)."""

    def __init__(self) -> None:
        self._buffer = ""
        self._released = 0

    def feed(self, delta: str) -> list[str]:
        self._buffer += delta
        units = split_units(self._buffer)
        ready = []
        while self._released < len(units) - 1 and _has_begun(units[self._released + 1]):
            ready.append(units[self._released])
            self._released += 1
        return ready

    def flush(self) -> list[str]:
        units = split_units(self._buffer)
        rest = units[self._released:]
        self._released = len(units)
        return rest

    @property
    def text(self) -> str:
        return self._buffer


def _has_begun(unit: str) -> bool:
    """True once a following sentence has real content, so the one before it can't still gain
    a citation. A half-received marker ("[E1") doesn't count."""
    unit = unit.lstrip()
    if unit.startswith("[") and "]" not in unit:
        return False
    return bool(re.search(r"\w", unit))
