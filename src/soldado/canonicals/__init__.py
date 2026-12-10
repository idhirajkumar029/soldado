"""Resolvers: one per entity family. Layer 1 calls these to get canonical keys.

Each resolver records how it resolved a value (`method`) and how sure it is
(`confidence`: 1.0 alias/exact, 0.9 normalised email, 0.5 unresolved), so later versions
can add HR-key joins, fuzzy matching or prompt-level extraction without touching Layer 1.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from soldado.config import Config
from soldado.extract import Extractor


@dataclass(frozen=True)
class CanonicalRef:
    key: str
    type: str
    attrs: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    method: str = "exact"


@dataclass
class ResolveContext:
    config: Config
    extractor: Extractor
    hints: dict[str, Any] = field(default_factory=dict)

    def with_hints(self, **hints: Any) -> ResolveContext:
        return ResolveContext(self.config, self.extractor, {**self.hints, **hints})


class Resolver(Protocol):
    entity_type: str

    def resolve(self, raw_value: Any, context: ResolveContext) -> CanonicalRef: ...


REGISTRY: dict[str, Callable[[Config], Resolver]] = {}


def register(entity_type: str):
    """Class decorator: register a resolver factory for an entity type."""

    def wrap(cls):
        cls.entity_type = entity_type
        REGISTRY[entity_type] = cls
        return cls

    return wrap


def build_resolvers(config: Config) -> dict[str, Resolver]:
    return {name: factory(config) for name, factory in REGISTRY.items()}


# Import the built-in resolvers so they register themselves.
from soldado.canonicals import agent, content, identity, location, tool  # noqa: E402,F401
