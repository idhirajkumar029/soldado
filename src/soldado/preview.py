"""Masked previews and invisible-character checks for content (no text is stored)."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from soldado.extract import Extractor, RegexExtractor

# Zero-width and bidirectional control characters: invisible, often used to hide text.
INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")

PLACEHOLDER = {"email": "[EMAIL]", "phone": "[PHONE]", "secret": "[SECRET]", "number": "[NUM]"}

_default = RegexExtractor()


def strip_invisible(text: str) -> str:
    return INVISIBLE.sub("", text)


def count_invisible(text: str) -> int:
    return len(INVISIBLE.findall(text))


def url_host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


# Unmasked text this short is never previewed: only its role and length are shown.
SHORT_TEXT = 80
PREVIEW_CHARS = 60


def masked_preview(text: str, n: int = PREVIEW_CHARS, extractor: Extractor | None = None,
                   role: str = "content") -> str:
    """Mask emails, phones, secrets, long numbers and URLs, then cut to `n` characters.

    If nothing was masked and the text is `SHORT_TEXT` characters or fewer, the preview is
    `[<role>, <N> chars]`: a short sentence with nothing to mask would otherwise be readable
    almost in full.
    """
    clean = strip_invisible(text)
    entities = (extractor or _default).extract(clean)
    out = clean
    masked = False
    for ent in sorted(entities, key=lambda e: e.span[0], reverse=True):
        if ent.kind == "url":
            repl = f"[URL:{url_host(ent.value) or 'unknown'}]"
        elif ent.kind in PLACEHOLDER:
            repl = PLACEHOLDER[ent.kind]
        else:
            continue
        out = out[: ent.span[0]] + repl + out[ent.span[1]:]
        masked = True
    out = re.sub(r"\s+", " ", out).strip()
    if not masked and len(text) <= SHORT_TEXT:
        return f"[{role}, {len(text)} chars]"
    if len(out) <= n:
        return out
    cut = out[:n]
    # Never leave half a placeholder at the end.
    if cut.rfind("[") > cut.rfind("]"):
        cut = cut[: cut.rfind("[")]
    return cut.rstrip() + "…"
