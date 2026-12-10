"""The shared vocabulary: node types, predicates and edge attributes.

Every adapter, resolver and rule speaks this vocabulary, so a grant read from Entra and a key
read from OpenAI land in the same graph with the same meaning.

Two layers, never mixed:
- **authority**: what is set up or allowed (a permission, a role, an owner, a seat, a label).
  It says what *could* happen. It must never look like something that happened.
- **activity**: what happened (a model call, a file opened, a message sent).

Three kinds of edge:
- **asserted**: a source system states it (Entra says María owns the app);
- **observed**: a log shows it happened (the usage report shows the key called a model);
- **derived**: inferred from other facts, with a confidence and the clues behind it.

Plug-ins add node types and predicates (`Registry.add_node_type`, `Registry.add_predicate`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from soldado.contract import parse_ts


class Layer(str, Enum):
    AUTHORITY = "authority"
    ACTIVITY = "activity"


class Kind(str, Enum):
    ASSERTED = "asserted"
    OBSERVED = "observed"
    DERIVED = "derived"


# Node type -> key template.
NODE_KEYS: dict[str, str] = {
    "person": "person:<canonical email>",
    "account": "account:<platform>:<id>",
    "group": "group:<platform>:<id>",
    "role": "role:<platform>:<name>",
    "application": "app:<platform>:<id>",
    "agent": "agent:<id>",
    "ai_project": "aiproject:<platform>:<id>",
    "service_account": "svcacct:<platform>:<id>",
    "credential": "cred:<platform>:<id>",
    "seat": "seat:<platform>:<id>",
    "model": "model:<platform>/<name>",
    "tool": "tool:<name>",
    "resource": "resource:<type>:<id>",
    "policy": "policy:<platform>:<id>",
}
PREFIX_TO_TYPE: dict[str, str] = {tpl.split(":", 1)[0]: name for name, tpl in NODE_KEYS.items()}

# Node keys from contract v0.1 keep working. `identity:<email>` stands for a person when the
# email is canonical, else for an account; it is mapped through `legacy_alias`, never by
# rewriting old outputs.
LEGACY_PREFIXES = ("identity", "agent", "content", "source", "tool", "resource", "dest",
                   "platform", "session")


@dataclass(frozen=True)
class PredicateDef:
    name: str
    family: str
    layer: Layer
    derived_only: bool = False
    meaning: str = ""


def _p(family: str, layer: Layer, names: str, derived: str = "") -> list[PredicateDef]:
    out = [PredicateDef(n, family, layer) for n in names.split()]
    out += [PredicateDef(n, family, layer, True) for n in derived.split()]
    return out


_DEFS: list[PredicateDef] = [
    *_p("structure", Layer.AUTHORITY, "account_of member_of has_role eligible_for"),
    *_p("ownership", Layer.AUTHORITY, "owns created_by"),
    *_p("authority", Layer.AUTHORITY,
        "granted consented_by authenticates_as excluded_from"),
    *_p("ai_platform", Layer.AUTHORITY, "belongs_to_project has_credential assigned_seat"),
    *_p("ai_platform", Layer.ACTIVITY, "calls_model"),
    *_p("activity", Layer.ACTIVITY, "invoked accessed sent received retrieved_from sent_to"),
]
PREDICATES: dict[str, PredicateDef] = {d.name: d for d in _DEFS}

# v0.1 predicates (soldado.schema.Predicate) and the layer each belongs to.
LEGACY_PREDICATE_LAYER: dict[str, Layer] = {
    "uses": Layer.ACTIVITY, "sent": Layer.ACTIVITY, "received": Layer.ACTIVITY,
    "called_model": Layer.ACTIVITY, "retrieved_from": Layer.ACTIVITY,
    "invoked": Layer.ACTIVITY, "accessed": Layer.ACTIVITY, "produced": Layer.ACTIVITY,
    "sent_to": Layer.ACTIVITY, "can_use": Layer.AUTHORITY,
}

# Which kinds each layer allows: an authority edge is stated by a source or derived, never
# "observed" as an event; an activity edge is observed in a log or derived from logs.
KINDS_BY_LAYER: dict[Layer, frozenset[Kind]] = {
    Layer.AUTHORITY: frozenset({Kind.ASSERTED, Kind.DERIVED}),
    Layer.ACTIVITY: frozenset({Kind.OBSERVED, Kind.DERIVED}),
}

# Confidence bands for derived edges, and how each is drawn. Lower bound inclusive.
BANDS: tuple[tuple[str, float, str], ...] = (
    ("confirmed", 0.80, "solid"),
    ("probable", 0.50, "dashed"),
    ("possible", 0.20, "dotted"),
)
NO_BAND = "none"


def band(confidence: float, kind: Kind | str = Kind.DERIVED) -> str:
    """Band for a link: asserted and observed links are always confirmed."""
    if Kind(kind) is not Kind.DERIVED:
        return "confirmed"
    for name, low, _ in BANDS:
        if confidence >= low:
            return name
    return NO_BAND


def line_style(band_name: str) -> str | None:
    """solid, dashed or dotted; None means the edge is not drawn (too uncertain)."""
    return {name: style for name, _, style in BANDS}.get(band_name)


class VocabularyError(ValueError):
    pass


@dataclass
class EdgeAttrs:
    """The attributes every v0.2 edge carries."""

    predicate: str
    kind: Kind
    layer: Layer
    source: str
    confidence: float = 1.0
    clues: list[dict[str, Any]] = field(default_factory=list)
    event_id: str | None = None
    valid_from: str | None = None
    valid_to: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"predicate": self.predicate, "kind": self.kind.value,
                "layer": self.layer.value, "confidence": self.confidence,
                "clues": list(self.clues), "source": self.source, "event_id": self.event_id,
                "valid_from": self.valid_from, "valid_to": self.valid_to,
                "band": band(self.confidence, self.kind)}


def edge(predicate: str, kind: Kind | str, source: str, *, confidence: float | None = None,
         clues: list[dict[str, Any]] | None = None, event_id: str | None = None,
         valid_from: str | None = None, valid_to: str | None = None) -> EdgeAttrs:
    """Build checked edge attributes. The layer comes from the predicate, never the caller."""
    pdef = predicate_def(predicate)
    if pdef is None:
        raise VocabularyError(f"unknown predicate {predicate!r}")
    kind = Kind(kind)
    if kind not in KINDS_BY_LAYER[pdef.layer]:
        raise VocabularyError(f"{predicate!r} is a {pdef.layer.value} edge: it cannot be "
                              f"{kind.value}")
    if pdef.derived_only and kind is not Kind.DERIVED:
        raise VocabularyError(f"{predicate!r} is only ever derived")
    if confidence is None:
        confidence = 1.0 if kind is not Kind.DERIVED else 0.0
    if not 0.0 <= confidence <= 1.0:
        raise VocabularyError(f"confidence {confidence} is outside 0..1")
    if kind is Kind.DERIVED and not clues:
        raise VocabularyError(f"derived {predicate!r} needs the clues behind it")
    if kind is not Kind.DERIVED and confidence != 1.0:
        raise VocabularyError(f"{kind.value} edges are certain (confidence 1.0)")
    if not source:
        raise VocabularyError("every edge names its source")
    for name, value in (("valid_from", valid_from), ("valid_to", valid_to)):
        if value is not None and parse_ts(value) is None:
            raise VocabularyError(f"{name} {value!r} is not an ISO-8601 timestamp")
    if valid_from and valid_to and parse_ts(valid_to) < parse_ts(valid_from):
        raise VocabularyError("valid_to is before valid_from")
    return EdgeAttrs(predicate, kind, pdef.layer, source, confidence, list(clues or []),
                     event_id, valid_from, valid_to)


_KEY = re.compile(r"^([a-z]+):(.+)$")


def _registry() -> Any:
    from soldado.plugins import active

    return active()


def predicate_def(name: str) -> PredicateDef | None:
    """The definition of an open or plug-in predicate, or None."""
    return PREDICATES.get(name) or _registry().predicates.get(name)


def node_keys() -> dict[str, str]:
    """Every node type and its key template: the open ones, then plug-ins'."""
    return {**NODE_KEYS, **_registry().node_types}


def node_type(key: str) -> str | None:
    """`app:entra:123` -> "application"; a legacy key -> its v0.1 type; else None."""
    match = _KEY.match(key)
    if not match:
        return None
    prefix = match.group(1)
    if prefix in PREFIX_TO_TYPE:
        return PREFIX_TO_TYPE[prefix]
    for name, template in _registry().node_types.items():
        if template.split(":", 1)[0] == prefix:
            return name
    return prefix if prefix in LEGACY_PREFIXES else None


def legacy_alias(key: str) -> str:
    """Map a v0.1 key to its v0.2 equivalent, for joins only.

    `identity:raj@corp.example` -> `person:raj@corp.example` (an email is a person's canonical key);
    `identity:unresolved:rmehta` -> `account:unknown:rmehta`; `platform:openai/gpt-4o` ->
    `model:openai/gpt-4o`. Other keys are returned unchanged.
    """
    if key.startswith("identity:"):
        rest = key[len("identity:"):]
        if "@" in rest and ":" not in rest:
            return f"person:{rest}"
        return f"account:unknown:{rest.split(':', 1)[-1]}"
    if key.startswith("platform:"):
        return f"model:{key[len('platform:'):]}"
    return key
