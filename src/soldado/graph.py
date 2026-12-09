"""SoldadoGraph: a networkx MultiDiGraph of canonical nodes and provenance-carrying triples."""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import networkx as nx

from soldado.schema import Node, Predicate, Triple


class SoldadoGraph:
    def __init__(self) -> None:
        self.g = nx.MultiDiGraph()
        self._triples: dict[str, Triple] = {}

    @classmethod
    def build(cls, nodes: Iterable[Node], triples: Iterable[Triple]) -> SoldadoGraph:
        graph = cls()
        for node in nodes:
            graph.g.add_node(node.key, type=node.type.value, **node.attrs)
        for triple in triples:
            graph.add_triple(triple)
        return graph

    def add_triple(self, t: Triple) -> None:
        self._triples[t.id] = t
        self.g.add_edge(t.s, t.o, key=t.id, predicate=t.p.value, ts=t.ts, session=t.session,
                        attrs=dict(t.attrs), prov=t.prov.to_dict())

    # queries --------------------------------------------------------------
    def node(self, key: str) -> dict[str, Any]:
        return dict(self.g.nodes[key])

    def has_node(self, key: str) -> bool:
        return key in self.g

    def nodes(self, type: str | None = None, **attr_filters: Any) -> list[dict[str, Any]]:
        out = []
        for key, attrs in self.g.nodes(data=True):
            if type is not None and attrs.get("type") != type:
                continue
            if any(attrs.get(k) != v for k, v in attr_filters.items()):
                continue
            out.append({"key": key, **attrs})
        return out

    def triples(self, session: str | None = None,
                predicate: str | Predicate | None = None) -> list[Triple]:
        want = predicate.value if isinstance(predicate, Predicate) else predicate
        items = [t for t in self._triples.values()
                 if (session is None or t.session == session)
                 and (want is None or t.p.value == want)]
        return sorted(items, key=lambda t: t.order)

    def triple(self, triple_id: str) -> Triple:
        return self._triples[triple_id]

    def session(self, session_id: str) -> SoldadoGraph:
        """Subgraph of one session's triples and the nodes they touch."""
        sub = SoldadoGraph()
        for t in self.triples(session=session_id):
            for key in (t.s, t.o):
                if key not in sub.g:
                    sub.g.add_node(key, **self.g.nodes[key])
            sub.add_triple(t)
        return sub

    def paths_from(self, node_key: str, max_depth: int = 6) -> list[list[Triple]]:
        """Maximal time-respecting simple paths that start at `node_key`.

        Each next edge happens at or after the previous one; config edges (no time) are
        not followed.
        """
        paths: list[list[Triple]] = []

        def walk(node: str, path: list[Triple], visited: set[str]) -> None:
            extended = False
            if len(path) < max_depth:
                for _, target, edge_id in self.g.out_edges(node, keys=True):
                    t = self._triples[edge_id]
                    if t.ts is None or target in visited:
                        continue
                    if path and t.order < path[-1].order:
                        continue
                    extended = True
                    walk(target, path + [t], visited | {target})
            if not extended and path:
                paths.append(path)

        if node_key in self.g:
            walk(node_key, [], {node_key})
        return paths

    # export ---------------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        from soldado import __version__

        data = nx.node_link_data(self.g, edges="edges")
        data["soldado_version"] = __version__
        return data

    def to_json(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False),
                              encoding="utf-8")

    def to_html(self, path: str | Path, highlight: set[str] | None = None) -> None:
        from soldado.viz import render

        render(self, path, highlight or set())

    def __len__(self) -> int:
        return self.g.number_of_nodes()
