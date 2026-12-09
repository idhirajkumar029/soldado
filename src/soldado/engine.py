"""Engine: raw -> canonical -> enriched -> graph -> estate -> findings, and the outputs.

The open engine builds the activity graph and the asserted estate. Plug-ins add the rest
through the registry (`soldado.plugins`): checks before a build, estate steps, rules,
finding steps, post-finding steps, output writers and summary contributors.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from soldado.canonicals import ResolveContext, build_resolvers
from soldado.canonicals.content import stored_event
from soldado.config import Config
from soldado.estate import Estate
from soldado.estate_build import EstateBuilder
from soldado.extract import Extractor, default_extractor
from soldado.graph import SoldadoGraph
from soldado.layers.canonical import CanonicalLayer, build_canonical
from soldado.layers.enrich import Session, enrich
from soldado.layers.raw import RawLayer, Reject, read_raw
from soldado.plugins import active
from soldado.rules_api import REGISTRY as RULES
from soldado.rules_api import RuleContext, RuleFn, run_rules
from soldado.schema import TIER_ORDER, Flag, Signal

# internal/: real identities, raw events and session ids. Analysts only; never share.
# share/: files a plug-in writes for sharing.
INTERNAL_DIR = "internal"
SHARE_DIR = "share"
# What the open package writes; plug-in writers add their own files.
INTERNAL_OUTPUTS = ("raw/events.valid.jsonl", "raw/rejects.jsonl", "triples.jsonl",
                    "graph.json", "graph.html", "estate.json")
OUTPUTS = tuple(f"{INTERNAL_DIR}/{n}" for n in INTERNAL_OUTPUTS)


@dataclass
class BuildContext:
    """What a build has so far, for plug-in steps."""

    config: Config
    raw: RawLayer
    canonical: CanonicalLayer
    sessions: dict[str, Session]
    graph: SoldadoGraph
    estate: Estate | None = None
    flags: list[Flag] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass
class BuildResult:
    raw: RawLayer
    canonical: CanonicalLayer
    sessions: dict[str, Session]
    graph: SoldadoGraph
    flags: list[Flag]
    config: Config
    extractor_name: str
    estate: Estate
    signals: list[Signal]
    # Anything a plug-in kept from the build (its writers read it back).
    extras: dict[str, Any] = field(default_factory=dict)
    # The valid events as written to internal/raw/ (content text replaced by its facts).
    stored_events: list[dict[str, Any]] | None = None

    @property
    def rejects(self) -> list[Reject]:
        return self.raw.rejects

    def flagged_edges(self) -> set[str]:
        return {t.id for f in self.flags for t in f.evidence}

    def flags_by_tier(self) -> dict[str, int]:
        """Flag counts per signal tier, most urgent first, tiers with no flags left out."""
        counts = Counter(f.tier for f in self.flags)
        return {t.value: counts[t] for t in TIER_ORDER if counts[t]}

    def signals_by_tier(self) -> dict[str, int]:
        counts = Counter(s.tier for s in self.signals)
        return {t.value: counts[t] for t in TIER_ORDER if counts[t]}

    def findings(self) -> list[dict[str, object]]:
        """Every finding, internal view: activity flags, then signals. Each keeps its summary
        template and the node keys behind it."""
        out: list[dict[str, object]] = []
        for item in [*self.flags, *self.signals]:
            data = item.to_dict()
            data["summary_template"] = item.summary_template
            data["summary_fields"] = dict(item.summary_fields)
            out.append(data)
        return out

    def write_all(self, out_dir: str | Path) -> list[Path]:
        """Write every output: the open `internal/` files, then each plug-in writer's."""
        base = Path(out_dir)
        internal = base / INTERNAL_DIR
        (internal / "raw").mkdir(parents=True, exist_ok=True)
        written: list[Path] = []

        def lines(path: Path, rows) -> None:
            with open(path, "w", encoding="utf-8") as handle:
                for row in rows:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            written.append(path)

        if self.stored_events is None:
            from soldado.extract import RegexExtractor

            self.stored_events = [stored_event(e.data, RegexExtractor()) for e in self.raw.events]
        lines(internal / "raw/events.valid.jsonl", self.stored_events)
        lines(internal / "raw/rejects.jsonl", (r.to_dict() for r in self.raw.rejects))
        lines(internal / "triples.jsonl", (t.to_dict() for t in self.canonical.triples))
        self.graph.to_json(internal / "graph.json")
        written.append(internal / "graph.json")
        self.graph.to_html(internal / "graph.html", self.flagged_edges())
        written.append(internal / "graph.html")
        self.estate.write(internal / "estate.json")
        written.append(internal / "estate.json")
        for writer in active().writers:
            written += writer(self, base)
        return written

    def summary(self) -> dict[str, object]:
        out: dict[str, object] = {
            "events_read": len(self.raw.events) + len(self.raw.rejects),
            "valid": len(self.raw.events),
            "rejected": len(self.raw.rejects),
            "nodes": self.graph.g.number_of_nodes(),
            "edges": self.graph.g.number_of_edges(),
            "sessions": len(self.sessions),
            "extractor": self.extractor_name,
            "estate_nodes": len(self.estate),
        }
        for contributor in active().summary_contributors:
            out.update(contributor.summary(self))
        return out


class Engine:
    def __init__(self, config_dir: str | Path = "config", extractor: Extractor | None = None,
                 rules: list[RuleFn] | None = None, demo: bool | None = None) -> None:
        """`demo` marks demo data; None reads SOLDADO_DEMO=1."""
        self.config = Config.load(config_dir)
        self.config.demo = demo if demo is not None else os.environ.get("SOLDADO_DEMO") == "1"
        self.extractor = extractor or default_extractor()
        self.extra_rules = list(rules or [])

    @classmethod
    def from_config(cls, config_dir: str | Path, **kwargs) -> Engine:
        return cls(config_dir, **kwargs)

    def build(self, events_path: str | Path) -> BuildResult:
        registry = active()
        for check in registry.checks:
            check(self.config)  # refuse before doing any work
        raw = read_raw(events_path)
        resolvers = build_resolvers(self.config)
        ctx = ResolveContext(self.config, self.extractor)
        canonical = build_canonical(raw, self.config, resolvers, ctx)
        sessions = enrich(raw, canonical, self.config)
        graph = SoldadoGraph.build(canonical.nodes.values(), canonical.triples)
        build = BuildContext(self.config, raw, canonical, sessions, graph)
        build.estate = EstateBuilder(self.config, context=build).build(
            [e.data for e in raw.events])
        rules = list(registry.rules)
        rules += [r for r in RULES.values() if r not in rules]
        rules += [r for r in self.extra_rules if r not in rules]
        build.flags = run_rules(RuleContext(graph, sessions, self.config), rules)
        for step in registry.finding_steps:
            for item in step(build):
                (build.signals if isinstance(item, Signal) else build.flags).append(item)
        for step in registry.post_finding_steps:
            step(build)
        stored = [stored_event(e.data, self.extractor) for e in raw.events]
        return BuildResult(raw, canonical, sessions, graph, build.flags, self.config,
                           getattr(self.extractor, "name", type(self.extractor).__name__),
                           build.estate, build.signals, build.extras, stored)
