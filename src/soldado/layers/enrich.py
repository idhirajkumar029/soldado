"""Layer 2: sessions, tiers, trust, policy labels, sensitivity and the untrusted marker."""

from __future__ import annotations

from dataclasses import dataclass, field
from fnmatch import fnmatch
from typing import Any

from soldado.config import Config
from soldado.layers.canonical import CanonicalLayer
from soldado.layers.raw import RawLayer
from soldado.schema import Node, NodeType, Predicate


@dataclass
class Session:
    session_id: str
    identity: str | None = None
    agent: str | None = None
    start: str | None = None
    end: str | None = None
    event_ids: list[str] = field(default_factory=list)
    has_untrusted_content: bool = False
    untrusted_since: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "session": self.session_id, "identity": self.identity, "agent": self.agent,
            "start": self.start, "end": self.end, "event_ids": list(self.event_ids),
            "has_untrusted_content": self.has_untrusted_content,
            "untrusted_since": self.untrusted_since,
        }


def domain_trusted(host: str | None, trusted: list[str]) -> bool:
    if not host:
        return False
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in trusted)


def match_policy(names: list[str], lists: dict[str, list[str]]) -> str | None:
    """blocked wins, then grey, then allowed. None when nothing matches."""
    for level in ("blocked", "grey", "allowed"):
        if any(fnmatch(name, pattern.lower()) for name in names for pattern in lists[level]):
            return level
    return None


def _label(node: Node, config: Config) -> None:
    key, attrs = node.key, node.attrs
    if node.type is NodeType.IDENTITY:
        entry = config.identities.get(key.split(":", 1)[1], {})
        attrs["tier"] = entry.get("tier", "standard")
    elif node.type is NodeType.TOOL:
        name = key.split(":", 1)[1]
        attrs["policy"] = match_policy([name], config.policy_lists["tools"]) or "allowed"
    elif node.type is NodeType.PLATFORM:
        name = key.split(":", 1)[1]
        attrs["policy"] = match_policy([name], config.policy_lists["platforms"]) or "grey"
    elif node.type in (NodeType.SOURCE, NodeType.DESTINATION):
        host = attrs.get("host")
        if host:
            attrs["trust"] = "trusted" if domain_trusted(host, config.trusted_domains) \
                else "untrusted"
            attrs["trust_basis"] = "domain"
        else:
            # A path or site name with no host is read as internal in v0.1.
            attrs["trust"] = "trusted" if node.type is NodeType.SOURCE else "untrusted"
            attrs["trust_basis"] = "no_host"
        group = "sources" if node.type is NodeType.SOURCE else "destinations"
        names = [key.split(":", 2)[-1].lower()] + ([host] if host else [])
        default = "allowed" if attrs["trust"] == "trusted" else "grey"
        attrs["policy"] = match_policy(names, config.policy_lists[group]) or default
        if node.type is NodeType.DESTINATION:
            attrs["external"] = attrs["trust"] == "untrusted"
    elif node.type is NodeType.RESOURCE:
        ref = key.split(":", 1)[1]
        sensitive = any(fnmatch(ref, pattern.lower()) for pattern in config.sensitive_resources)
        attrs["sensitivity"] = "sensitive" if sensitive else "normal"


def enrich(raw: RawLayer, canonical: CanonicalLayer, config: Config) -> dict[str, Session]:
    for node in canonical.nodes.values():
        _label(node, config)

    sessions: dict[str, Session] = {}
    for event in sorted(raw.events, key=lambda e: (e.when, e.line_no)):
        sid = event.get("session")
        if not sid or event.event_id not in canonical.event_refs:
            continue  # a v0.2 estate fact: not part of an AI session
        session = sessions.setdefault(sid, Session(sid))
        refs = canonical.event_refs.get(event.event_id, {})
        session.identity = session.identity or refs.get("identity")
        session.agent = session.agent or refs.get("agent")
        session.start = session.start or event.ts
        session.end = event.ts
        session.event_ids.append(event.event_id)

    for triple in sorted((t for t in canonical.triples if t.session), key=lambda t: t.order):
        if triple.p is not Predicate.RETRIEVED_FROM:
            continue
        source = canonical.nodes[triple.o]
        session = sessions[triple.session]
        if source.attrs.get("trust") == "untrusted" and not session.has_untrusted_content:
            session.has_untrusted_content = True
            session.untrusted_since = triple.ts
    return sessions
