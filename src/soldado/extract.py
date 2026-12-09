"""Entity extraction from text: emails, URLs, phones, secrets, long numbers.

The regex extractor is the default. A spaCy extractor is used automatically when spaCy
and `en_core_web_sm` load; otherwise everything falls back to regex silently.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Entity:
    kind: str  # email | url | phone | secret | number | org
    value: str
    span: tuple[int, int]


class Extractor(Protocol):
    name: str

    def extract(self, text: str) -> list[Entity]: ...


SECRET_PATTERNS = [
    r"sk-[A-Za-z0-9]{20,}",
    r"AKIA[0-9A-Z]{16}",
    r"ghp_[A-Za-z0-9]{36}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    r"(?i:(?:api[_-]?key|token|secret)\s*[:=]\s*\S{12,})",
]

# Priority order: earlier kinds win when spans overlap.
PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("secret", re.compile("|".join(SECRET_PATTERNS))),
    ("url", re.compile(r"https?://[^\s<>\"']+")),
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("phone", re.compile(r"(?<![\w])\+?\d[\d\s().-]{7,}\d(?![\w])")),
    ("number", re.compile(r"(?<!\d)\d{9,}(?!\d)")),
]


def _overlaps(span: tuple[int, int], taken: list[tuple[int, int]]) -> bool:
    return any(span[0] < end and start < span[1] for start, end in taken)


class RegexExtractor:
    name = "regex"

    def extract(self, text: str) -> list[Entity]:
        found: list[Entity] = []
        taken: list[tuple[int, int]] = []
        for kind, pattern in PATTERNS:
            for match in pattern.finditer(text):
                value = match.group(0)
                if kind == "url":
                    value = value.rstrip(".,;:)!?")
                span = (match.start(), match.start() + len(value))
                if kind == "phone" and sum(ch.isdigit() for ch in value) < 10:
                    continue
                if _overlaps(span, taken):
                    continue
                taken.append(span)
                found.append(Entity(kind, value, span))
        return sorted(found, key=lambda e: e.span)


class SpacyExtractor:
    """spaCy with an EntityRuler for the same kinds, plus ORG entities.

    The regex pass still runs and wins on overlaps, so spaCy only ever adds.
    """

    name = "spacy"

    def __init__(self, model: str = "en_core_web_sm") -> None:
        import spacy  # noqa: PLC0415 - optional dependency

        self._nlp = spacy.load(model)
        if "entity_ruler" not in self._nlp.pipe_names:
            ruler = self._nlp.add_pipe("entity_ruler", before="ner")
            ruler.add_patterns([
                {"label": "EMAIL", "pattern": [{"LIKE_EMAIL": True}]},
                {"label": "URL", "pattern": [{"LIKE_URL": True}]},
            ])
        self._regex = RegexExtractor()

    def extract(self, text: str) -> list[Entity]:
        found = self._regex.extract(text)
        taken = [e.span for e in found]
        for ent in self._nlp(text).ents:
            if ent.label_ != "ORG":
                continue
            span = (ent.start_char, ent.end_char)
            if not _overlaps(span, taken):
                taken.append(span)
                found.append(Entity("org", ent.text, span))
        return sorted(found, key=lambda e: e.span)


def default_extractor() -> Extractor:
    try:
        return SpacyExtractor()
    except Exception:  # spaCy or its model missing: regex is the documented fallback
        return RegexExtractor()
