"""Content: normalise and hash. No prompt understanding.

The raw text is used here only in memory, to compute the hash and the light flags (pii,
secret). It is never stored: not on the node, and not in the raw copy under out/. With
slices.yaml `content.preview: true` the node also keeps a short masked preview.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from typing import Any

from soldado.canonicals import CanonicalRef, ResolveContext, register
from soldado.canonicals.location import is_url, mask_url
from soldado.config import Config
from soldado.extract import Extractor
from soldado.preview import count_invisible, masked_preview

PII_KINDS = {"email", "phone", "number"}


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text)).strip()


def content_hash(text: str) -> str:
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()


def content_facts(text: str, extractor: Extractor) -> dict[str, Any]:
    """What Soldado keeps of a text: its hash, length and pii/secret flags."""
    kinds = {e.kind for e in extractor.extract(text)}
    return {"sha256": content_hash(text), "length": len(text),
            "pii": bool(kinds & PII_KINDS), "secret": "secret" in kinds}


def _mask_urls(value: Any) -> Any:
    if isinstance(value, str):
        return mask_url(value) if is_url(value) else value
    if isinstance(value, list):
        return [_mask_urls(v) for v in value]
    if isinstance(value, dict):
        return {k: _mask_urls(v) for k, v in value.items()}
    return value


def stored_event(data: dict[str, Any], extractor: Extractor) -> dict[str, Any]:
    """The copy of a valid event written to out/internal/raw/: as received, except that
    `content` text is replaced by its facts (`{"redacted": true, "sha256": ...}`) and every
    URL has its query values masked, as on the graph."""
    stored = {k: _mask_urls(v) for k, v in data.items() if k != "content"}
    text = data.get("content")
    if "content" in data:
        stored["content"] = ({"redacted": True, **content_facts(text, extractor)}
                             if isinstance(text, str) else data["content"])
    return {k: stored[k] for k in data}  # keep the key order


@register("content")
class ContentResolver:
    entity_type = "content"

    def __init__(self, config: Config) -> None:
        self.config = config

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        text = str(raw_value)
        facts = content_facts(text, context.extractor)
        role = context.hints.get("role", "unknown")
        attrs = {
            "role": role,
            "sha256": facts["sha256"],
            "length": facts["length"],
            "pii": facts["pii"],
            "secret": facts["secret"],
            "invisible_chars": count_invisible(text),
        }
        if self.config.content_preview:
            attrs["masked_preview"] = masked_preview(text, extractor=context.extractor, role=role)
        return CanonicalRef(f"content:{facts['sha256'][:16]}", "content", attrs, 1.0, "sha256")
