"""The estate graph: who and what exists, who owns or may use what, and what was used.

Nodes use the shared vocabulary's keys (`person:`, `account:`, `app:`, `cred:` ...). Every
edge is built through `soldado.vocabulary.edge`, so it carries its layer, kind, source,
confidence and, when derived, the clues behind it.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import networkx as nx

from soldado.vocabulary import EdgeAttrs, edge, node_type

# The top-level keys of estate.json that the open build writes.
BASE_KEYS = ("as_of", "nodes", "edges", "data_issues")


class Estate:
    def __init__(self, as_of: str | None = None) -> None:
        self.g = nx.MultiDiGraph()
        self.as_of = as_of
        self._n = 0
        # Records that could not be tied to the estate (usage for a key not in the key
        # export, ...).
        self.data_issues: list[dict[str, Any]] = []
        # Plug-ins' own top-level entries of estate.json: written by `to_dict`, read back by
        # `from_dict`.
        self.extra: dict[str, Any] = {}

    # nodes ----------------------------------------------------------------------
    def node(self, key: str, **attrs: Any) -> str:
        """Add or merge a node. Existing attributes win unless the new value is not None."""
        if key not in self.g:
            self.g.add_node(key, type=node_type(key) or "unknown")
        current = self.g.nodes[key]
        for name, value in attrs.items():
            if value is not None:
                current[name] = value
        return key

    def has(self, key: str) -> bool:
        return key in self.g

    def attrs(self, key: str) -> dict[str, Any]:
        return dict(self.g.nodes[key]) if key in self.g else {}

    def get(self, key: str, name: str, default: Any = None) -> Any:
        return self.g.nodes[key].get(name, default) if key in self.g else default

    def nodes(self, ntype: str | None = None) -> list[str]:
        return sorted(k for k, a in self.g.nodes(data=True)
                      if ntype is None or a.get("type") == ntype)

    # edges ----------------------------------------------------------------------
    def link(self, s: str, predicate: str, o: str, kind: str, source: str, *,
             confidence: float | None = None, clues: list[dict[str, Any]] | None = None,
             event_id: str | None = None, valid_from: str | None = None,
             valid_to: str | None = None, **detail: Any) -> str:
        attrs: EdgeAttrs = edge(predicate, kind, source, confidence=confidence, clues=clues,
                                event_id=event_id, valid_from=valid_from, valid_to=valid_to)
        for key in (s, o):
            if key not in self.g:
                self.node(key)
        self._n += 1
        eid = f"e{self._n:05d}"
        self.g.add_edge(s, o, key=eid, id=eid, **attrs.to_dict(),
                        detail={k: v for k, v in detail.items() if v is not None})
        return eid

    def edges(self, predicate: str | None = None, s: str | None = None,
              o: str | None = None) -> list[dict[str, Any]]:
        if s is not None:
            items = self.g.out_edges(s, keys=True, data=True) if s in self.g else []
        elif o is not None:
            items = self.g.in_edges(o, keys=True, data=True) if o in self.g else []
        else:
            items = self.g.edges(keys=True, data=True)
        out = []
        for src, dst, _, data in items:
            if predicate is not None and data["predicate"] != predicate:
                continue
            if o is not None and dst != o:
                continue
            out.append({"s": src, "o": dst, **data})
        return sorted(out, key=lambda e: e["id"])

    def edge_by_id(self, eid: str) -> dict[str, Any] | None:
        for src, dst, key, data in self.g.edges(keys=True, data=True):
            if key == eid:
                return {"s": src, "o": dst, **data}
        return None

    def targets(self, s: str, predicate: str) -> list[str]:
        return sorted({e["o"] for e in self.edges(predicate, s=s)})

    def sources(self, o: str, predicate: str) -> list[str]:
        return sorted({e["s"] for e in self.edges(predicate, o=o)})

    # export ---------------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "as_of": self.as_of,
            "nodes": [{"key": k, **a} for k, a in sorted(self.g.nodes(data=True))],
            "edges": [{"s": s, "o": o, **d} for s, o, _, d in
                      sorted(self.g.edges(keys=True, data=True), key=lambda x: x[2])],
            "data_issues": self.data_issues,
            **{k: v for k, v in self.extra.items() if k not in BASE_KEYS},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Estate:
        est = cls(data.get("as_of"))
        for node in data.get("nodes") or []:
            attrs = dict(node)
            est.g.add_node(attrs.pop("key"), **attrs)
        for e in data.get("edges") or []:
            attrs = dict(e)
            s, o = attrs.pop("s"), attrs.pop("o")
            est.g.add_edge(s, o, key=attrs["id"], **attrs)
        est.data_issues = list(data.get("data_issues") or [])
        est.extra = {k: v for k, v in data.items() if k not in BASE_KEYS}
        return est

    @classmethod
    def read(cls, path: str | Path) -> Estate:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def write(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False,
                                         default=str), encoding="utf-8")

    def __len__(self) -> int:
        return self.g.number_of_nodes()
