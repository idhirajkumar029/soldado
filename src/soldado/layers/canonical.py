"""Layer 1: turn raw events into canonical nodes and triples, each with provenance.

A thin orchestrator: every name goes through a resolver in `soldado.canonicals`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from soldado.canonicals import CanonicalRef, ResolveContext, Resolver
from soldado.canonicals.location import mask_url
from soldado.config import Config
from soldado.contract import is_interaction
from soldado.layers.raw import RawEvent, RawLayer
from soldado.schema import Node, NodeType, Predicate, Provenance, Triple

VERSION = "0.1"
RESOURCE_ARGS = ("path", "file", "site", "table", "resource", "attachment")
DESTINATION_ARGS = ("to", "recipient", "url", "endpoint")


@dataclass
class CanonicalLayer:
    nodes: dict[str, Node] = field(default_factory=dict)
    triples: list[Triple] = field(default_factory=list)
    # event_id -> {"identity": key, "agent": key | None}
    event_refs: dict[str, dict[str, str | None]] = field(default_factory=dict)


class _Builder:
    def __init__(self, config: Config, resolvers: dict[str, Resolver], ctx: ResolveContext):
        self.config = config
        self.resolvers = resolvers
        self.ctx = ctx
        self.layer = CanonicalLayer()
        self.seq = 0

    # nodes ----------------------------------------------------------------
    def node(self, ref: CanonicalRef, seen_as: str | None = None) -> str:
        existing = self.layer.nodes.get(ref.key)
        if existing is None:
            attrs = dict(ref.attrs)
            attrs["method"] = ref.method
            attrs["confidence"] = ref.confidence
            existing = Node(ref.key, NodeType(ref.type), attrs)
            self.layer.nodes[ref.key] = existing
        else:
            if ref.confidence > existing.attrs.get("confidence", 0):
                existing.attrs.update(method=ref.method, confidence=ref.confidence)
            if ref.type == "content" and ref.attrs.get("role") != existing.attrs.get("role"):
                roles = set(existing.attrs.get("roles", [existing.attrs.get("role")]))
                roles.add(ref.attrs.get("role"))
                existing.attrs["roles"] = sorted(r for r in roles if r)
        if seen_as is not None:
            seen = existing.attrs.setdefault("seen_as", [])
            if seen_as not in seen:
                seen.append(seen_as)
        return ref.key

    def resolve(self, kind: str, value: Any, **hints: Any) -> CanonicalRef:
        ctx = self.ctx.with_hints(**hints) if hints else self.ctx
        return self.resolvers[kind].resolve(value, ctx)

    # triples --------------------------------------------------------------
    def triple(self, s: str, p: Predicate, o: str, event: RawEvent | None,
               attrs: dict[str, Any] | None = None) -> Triple:
        self.seq += 1
        if event is not None:
            prov = Provenance(
                layer="canonical",
                derived_by=f"canonical.{event.get('type')}@{VERSION}",
                event_id=event.event_id,
                source_system=event.get("source_system"),
                raw_hash=event.raw_hash,
            )
            ts, session = event.ts, event.get("session")
        else:
            prov = Provenance(layer="config", derived_by=f"config.aliases@{VERSION}")
            ts = session = None
        triple = Triple(f"t{self.seq:04d}", s, p, o, prov, self.seq, ts, session, attrs or {})
        self.layer.triples.append(triple)
        return triple

    # events ---------------------------------------------------------------
    def event(self, ev: RawEvent) -> None:
        etype = ev.get("type")
        identity = self.node(self.resolve("identity", ev.get("actor")), ev.get("actor"))
        agent = None
        if ev.get("agent"):
            agent = self.node(self.resolve("agent", ev.get("agent")), ev.get("agent"))
        self.layer.event_refs[ev.event_id] = {"identity": identity, "agent": agent}

        if etype == "signin":
            return
        assert agent is not None  # the contract requires it for every other type
        if etype == "agent_session":
            self.triple(identity, Predicate.USES, agent, ev)
        elif etype == "prompt":
            content = self.node(self.resolve("content", ev.get("content"), role="prompt"))
            self.triple(identity, Predicate.SENT, content, ev)
            self.triple(agent, Predicate.RECEIVED, content, ev)
            if ev.get("model"):
                platform = self.node(self.resolve("platform", ev.get("model")))
                self.triple(agent, Predicate.CALLED_MODEL, platform, ev)
        elif etype == "retrieval":
            content = self.node(self.resolve("content", ev.get("content"), role="retrieved"))
            source = self.node(self.resolve("source", ev.get("source")))
            self.triple(agent, Predicate.RECEIVED, content, ev)
            self.triple(content, Predicate.RETRIEVED_FROM, source, ev)
        elif etype == "tool_call":
            self.tool_call(ev, agent)
        elif etype == "response":
            content = self.node(self.resolve("content", ev.get("content"), role="output"))
            self.triple(agent, Predicate.PRODUCED, content, ev)

    def tool_call(self, ev: RawEvent, agent: str) -> None:
        tool = self.node(self.resolve("tool", ev.get("tool")), ev.get("tool"))
        tool_name = tool.split(":", 1)[1]
        args = ev.get("args") or {}
        egress = tool_name in self.config.egress_tools
        attrs: dict[str, Any] = {}
        if not egress and isinstance(args.get("url"), str):
            attrs["target_url"] = mask_url(args["url"])
        self.triple(agent, Predicate.INVOKED, tool, ev, attrs)

        targets: list[tuple[str, str]] = []
        if ev.get("target"):
            targets.append(("target", ev.get("target")))
        targets += [(k, args[k]) for k in RESOURCE_ARGS if isinstance(args.get(k), str)]
        for name, value in targets:
            resource = self.node(self.resolve("resource", value, field=name))
            self.triple(tool, Predicate.ACCESSED, resource, ev, {"via": name})

        if egress:
            for name in DESTINATION_ARGS:
                value = args.get(name)
                values = value if isinstance(value, list) else [value]
                for item in values:
                    if isinstance(item, str) and item.strip():
                        dest = self.node(self.resolve("destination", item))
                        self.triple(tool, Predicate.SENT_TO, dest, ev, {"via": name})

    def entitlements(self) -> None:
        for name, entry in self.config.agents.items():
            agent = self.node(self.resolve("agent", name))
            for tool_name in entry.get("can_use") or []:
                tool = self.node(self.resolve("tool", tool_name))
                self.triple(agent, Predicate.CAN_USE, tool, None)


def build_canonical(raw: RawLayer, config: Config, resolvers: dict[str, Resolver],
                    ctx: ResolveContext) -> CanonicalLayer:
    builder = _Builder(config, resolvers, ctx)
    for event in raw.events:
        # v0.2 estate facts (grants, ownership, usage...) are validated and kept in the raw
        # layer; the estate graph (estate_build.py) maps them.
        if is_interaction(event.get("type")):
            builder.event(event)
    builder.entitlements()
    return builder.layer
