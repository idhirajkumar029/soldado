"""Read a finished build back from `out/` (for `soldado view` and plug-in commands).

The open build writes `graph.json` and `estate.json`. Findings (`flags.json`) are read when a
plug-in wrote them, and are empty otherwise; plug-ins read their other files through
`Registry.add_output_loader`."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from soldado.estate import Estate
from soldado.schema import TIER_ORDER, Tier
from soldado.vocabulary import LEGACY_PREDICATE_LAYER, legacy_alias, node_type


class OutputsError(ValueError):
    pass


@dataclass
class BuildOutputs:
    base: Path
    graph: dict[str, Any]
    estate: Estate
    findings: list[dict[str, Any]]

    @classmethod
    def load(cls, out_dir: str | Path) -> BuildOutputs:
        base = Path(out_dir)
        internal = base / "internal"
        needed = ("graph.json", "estate.json")
        missing = [n for n in needed if not (internal / n).is_file()]
        if missing:
            raise OutputsError(f"{internal} is not a build output (missing "
                               f"{', '.join(missing)}): run `soldado build` first")
        est = Estate.read(internal / "estate.json")
        flags = internal / "flags.json"
        findings = json.loads(flags.read_text(encoding="utf-8")) if flags.is_file() else []
        outputs = cls(base, json.loads((internal / "graph.json").read_text(encoding="utf-8")),
                      est, findings)
        from soldado.plugins import active

        for loader in active().output_loaders:
            loader(internal, outputs)
        return outputs

    # activity graph (v0.1) -------------------------------------------------------
    def activity_nodes(self) -> dict[str, dict[str, Any]]:
        return {n["id"]: {k: v for k, v in n.items() if k != "id"}
                for n in self.graph.get("nodes", [])}

    def activity_edges(self) -> list[dict[str, Any]]:
        out = []
        for e in self.graph.get("edges", []):
            predicate = e.get("predicate")
            layer = LEGACY_PREDICATE_LAYER.get(predicate, "activity")
            layer = getattr(layer, "value", layer)
            out.append({"s": e["source"], "o": e["target"], "id": e.get("key"),
                        "predicate": predicate, "layer": layer,
                        "kind": "asserted" if layer == "authority" else "observed",
                        "band": "confirmed", "ts": e.get("ts"),
                        "session": e.get("session"), "source": (e.get("prov") or {})
                        .get("source_system")})
        return out

    # helpers ----------------------------------------------------------------------
    def ntype(self, key: str) -> str:
        if self.estate.has(key):
            return str(self.estate.get(key, "type"))
        nodes = self.activity_nodes()
        if key in nodes and nodes[key].get("type"):
            return str(nodes[key]["type"])
        return node_type(key) or "unknown"

    def finding_nodes(self, finding: dict[str, Any]) -> list[str]:
        keys = [finding.get("subject") or finding.get("identity")]
        keys += list((finding.get("summary_fields") or {}).values())
        for e in finding.get("evidence") or []:
            keys += [e.get("s"), e.get("o")]
        seen: list[str] = []
        for k in keys:
            if isinstance(k, str) and k and k not in seen:
                seen.append(k)
        return seen

    def node_tiers(self) -> dict[str, str]:
        """The most urgent tier of any finding a node is the subject of (or, for an activity
        flag, the identity or the entity in its summary)."""
        best: dict[str, str] = {}
        for f in self.findings:
            keys = [f.get("subject") or f.get("identity")]
            keys += list((f.get("summary_fields") or {}).values())
            for key in keys:
                if not isinstance(key, str):
                    continue
                for k in {key, legacy_alias(key)}:
                    tier = f["tier"]
                    old = best.get(k)
                    if old is None or TIER_ORDER.index(Tier(tier)) < \
                            TIER_ORDER.index(Tier(old)):
                        best[k] = tier
        return best

    def units(self, key: str) -> list[str]:
        """Business units a node belongs to: a person's department; an app's or a
        credential's owners' departments."""
        est = self.estate
        key = legacy_alias(key)
        if not est.has(key):
            return []
        if key.startswith("person:"):
            dept = est.get(key, "department")
            return [dept] if dept else []
        owners = [k for k in est.sources(key, "owns") if k.startswith("person:")]
        for svc in est.sources(key, "has_credential"):
            for project in est.targets(svc, "belongs_to_project"):
                owners += est.sources(project, "owns")
        return sorted({d for d in (est.get(p, "department") for p in owners) if d})
