"""Core data shapes: nodes, triples, provenance and flags."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class NodeType(str, Enum):
    IDENTITY = "identity"
    AGENT = "agent"
    CONTENT = "content"
    SOURCE = "source"
    TOOL = "tool"
    RESOURCE = "resource"
    DESTINATION = "destination"
    PLATFORM = "platform"


class Predicate(str, Enum):
    USES = "uses"
    SENT = "sent"
    RECEIVED = "received"
    RETRIEVED_FROM = "retrieved_from"
    INVOKED = "invoked"
    ACCESSED = "accessed"
    SENT_TO = "sent_to"
    CALLED_MODEL = "called_model"
    PRODUCED = "produced"
    CAN_USE = "can_use"


def sortable_ts(ts: str | None) -> str:
    """`...:07Z` and `...:07.5Z` compare correctly once the fraction is padded."""
    if not ts:
        return ""
    body = ts[:-1] if ts.endswith("Z") else ts
    if "." not in body:
        body += ".000000"
    whole, frac = body.split(".", 1)
    return f"{whole}.{frac:0<6}"


@dataclass
class Provenance:
    """Where a triple came from. Config-derived triples have no event."""

    layer: str
    derived_by: str
    event_id: str | None = None
    source_system: str | None = None
    raw_hash: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.event_id is not None:
            out["event_id"] = self.event_id
        if self.source_system is not None:
            out["source_system"] = self.source_system
        if self.raw_hash is not None:
            out["raw_hash"] = self.raw_hash
        out["layer"] = self.layer
        out["derived_by"] = self.derived_by
        return out


@dataclass
class Node:
    key: str
    type: NodeType
    attrs: dict[str, Any] = field(default_factory=dict)


@dataclass
class Triple:
    id: str
    s: str
    p: Predicate
    o: str
    prov: Provenance
    seq: int
    ts: str | None = None
    session: str | None = None
    attrs: dict[str, Any] = field(default_factory=dict)

    @property
    def order(self) -> tuple[str, int]:
        """Sort key: time first, then input order."""
        return (sortable_ts(self.ts), self.seq)

    @property
    def event_id(self) -> str | None:
        return self.prov.event_id

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "s": self.s,
            "p": self.p.value,
            "o": self.o,
            "ts": self.ts,
            "session": self.session,
            "attrs": dict(self.attrs),
            "prov": self.prov.to_dict(),
        }


class Tier(str, Enum):
    """How much attention a signal needs. Replaces the old low/medium/high/critical scale."""

    URGENT_REVIEW_NEEDED = "urgent_review_needed"
    HIGHLIGHTED = "highlighted"
    NORMAL = "normal"

    @property
    def label(self) -> str:
        return TIER_LABELS[self]


TIER_LABELS = {
    Tier.URGENT_REVIEW_NEEDED: "Urgent review needed",
    Tier.HIGHLIGHTED: "Highlighted",
    Tier.NORMAL: "Normal",
}
# Most urgent first: the order for summaries and sorting.
TIER_ORDER = (Tier.URGENT_REVIEW_NEEDED, Tier.HIGHLIGHTED, Tier.NORMAL)


def raise_tier(tier: Tier) -> Tier:
    """One tier up, capped at Urgent review needed."""
    index = TIER_ORDER.index(Tier(tier))
    return TIER_ORDER[max(0, index - 1)]


@dataclass
class Flag:
    """A rule's finding. `summary_fields` holds node keys so slices can mask them."""

    flag_id: str
    rule: str
    tier: Tier
    session: str
    identity: str | None
    evidence: list[Triple]
    summary_template: str
    summary_fields: dict[str, str] = field(default_factory=dict)
    # Set when a plug-in changes the tier: {"from": tier, "reason": ..., "resources": [keys]}.
    raised: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        self.tier = Tier(self.tier)

    def summary(self, key_fn=None) -> str:
        fields = {k: (key_fn(v) if key_fn else v) for k, v in self.summary_fields.items()}
        return self.summary_template.format(**fields)

    def to_dict(self, key_fn=None, session_fn=None) -> dict[str, Any]:
        """`key_fn` masks node keys and `session_fn` masks the session id (slices pass both)."""

        def k(value: str | None) -> str | None:
            return key_fn(value) if (key_fn and value) else value

        return {
            "flag_id": self.flag_id,
            "rule": self.rule,
            "tier": self.tier.value,
            "tier_label": self.tier.label,
            "session": session_fn(self.session) if session_fn else self.session,
            "identity": k(self.identity),
            "summary": self.summary(key_fn),
            "evidence": [
                {"triple_id": t.id, "event_id": t.event_id, "ts": t.ts,
                 "s": k(t.s), "p": t.p.value, "o": k(t.o)}
                for t in self.evidence
            ],
            **({"raised": {**self.raised,
                           "resources": [k(r) for r in self.raised.get("resources", [])]}}
               if self.raised else {}),
        }


@dataclass
class Signal:
    """An estate finding, from a plug-in's estate checks.

    `summary_fields` hold node keys only, so a share slice can mask them. `facts` are the
    readable details (names, dates, counts) and stay in internal outputs. `missing` says which
    data was not available, so a finding never looks more certain than its inputs.
    """

    signal_id: str
    rule: str
    tier: Tier
    subject: str
    title: str
    summary_template: str
    summary_fields: dict[str, str] = field(default_factory=dict)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    facts: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    actors: list[str] = field(default_factory=list)
    cites: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.tier = Tier(self.tier)

    def summary(self, key_fn=None) -> str:
        fields = {k: (key_fn(v) if key_fn else v) for k, v in self.summary_fields.items()}
        return self.summary_template.format(**fields)

    def to_dict(self, key_fn=None, internal: bool = True) -> dict[str, Any]:
        """`key_fn` masks node keys (share slices); `internal=False` drops the facts."""

        def k(value: str | None) -> str | None:
            return key_fn(value) if (key_fn and value) else value

        out: dict[str, Any] = {
            "flag_id": self.signal_id,
            "rule": self.rule,
            "title": self.title,
            "tier": self.tier.value,
            "tier_label": self.tier.label,
            "subject": k(self.subject),
            "summary": self.summary(key_fn),
            "evidence": [{**e, "s": k(e.get("s")), "o": k(e.get("o"))} if "s" in e else dict(e)
                         for e in self.evidence],
            "missing": list(self.missing),
            "cites": list(self.cites),
        }
        if internal:
            out["facts"] = list(self.facts)
            out["actors"] = list(self.actors)
        return out
