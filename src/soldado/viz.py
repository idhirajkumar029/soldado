"""Self-contained interactive graph page (pyvis, resources inlined, no network)."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pyvis.network import Network

if TYPE_CHECKING:
    from soldado.graph import SoldadoGraph

COLOURS = {
    "identity": "#4e79a7",
    "agent": "#9c6ade",
    "content": "#bab0ac",
    "source": "#59a14f",
    "tool": "#f28e2b",
    "resource": "#76b7b2",
    "destination": "#edc948",
    "platform": "#b07aa1",
}
RED = "#d62728"
NEUTRAL_EDGE = "#9aa0a6"
TIER_SIZE = {"standard": 22, "elevated": 30, "privileged": 40}

# Attributes never shown in a tooltip.
HIDDEN = {"type", "sha256"}

OPTIONS = {
    "physics": {
        "solver": "forceAtlas2Based",
        "forceAtlas2Based": {"gravitationalConstant": -60, "springLength": 120},
        "stabilization": {"enabled": True, "iterations": 400},
    },
    "edges": {"arrows": {"to": {"enabled": True, "scaleFactor": 0.6}},
              "smooth": {"type": "dynamic"}, "font": {"size": 10, "align": "middle"}},
    "nodes": {"font": {"size": 12}},
    "interaction": {"hover": True, "tooltipDelay": 120},
}


def _label(key: str, attrs: dict[str, Any]) -> str:
    if attrs.get("type") == "content":
        return f"{attrs.get('role', 'content')}\n{key.split(':', 1)[1][:8]}"
    return key.split(":", 1)[1] if ":" in key else key


def _tooltip(key: str, attrs: dict[str, Any]) -> str:
    lines = [key, f"type: {attrs.get('type')}"]
    for name, value in attrs.items():
        if name in HIDDEN:
            continue
        lines.append(f"{name}: {value}")
    return "\n".join(lines)


def _legend() -> str:
    items = "".join(
        f'<span style="display:inline-flex;align-items:center;margin-right:12px">'
        f'<span style="width:12px;height:12px;border-radius:50%;background:{colour};'
        f'display:inline-block;margin-right:5px"></span>{name}</span>'
        for name, colour in COLOURS.items()
    )
    return (
        '<div style="position:fixed;top:10px;left:10px;z-index:10;background:#fff;'
        'border:1px solid #ddd;border-radius:6px;padding:8px 10px;font:12px sans-serif">'
        '<div style="font-weight:600;margin-bottom:4px">Soldado graph</div>'
        f"<div>{items}</div>"
        f'<div style="margin-top:6px"><span style="color:{RED};font-weight:600">red</span>'
        " edges: a flag's evidence path · red border: untrusted source / external destination"
        " · larger identity: higher tier</div></div>"
    )


def render(graph: SoldadoGraph, path: str | Path, highlight: set[str]) -> Path:
    net = Network(height="100vh", width="100%", directed=True, cdn_resources="in_line",
                  bgcolor="#ffffff")
    for key, attrs in graph.g.nodes(data=True):
        ntype = attrs.get("type", "")
        colour: dict[str, str] | str = COLOURS.get(ntype, "#cccccc")
        border_width = 1
        if attrs.get("trust") == "untrusted" or attrs.get("external"):
            colour = {"background": COLOURS.get(ntype, "#cccccc"), "border": RED}
            border_width = 4
        size = TIER_SIZE.get(attrs.get("tier", ""), 18) if ntype == "identity" else 16
        shape = "box" if ntype == "content" else "dot"
        net.add_node(key, label=_label(key, attrs), title=_tooltip(key, attrs), color=colour,
                     size=size, shape=shape, borderWidth=border_width)
    for s, o, edge_id, data in graph.g.edges(keys=True, data=True):
        flagged = edge_id in highlight
        prov = data.get("prov") or {}
        title = (f"{data.get('predicate')}\nts: {data.get('ts')}\n"
                 f"event_id: {prov.get('event_id', '(config)')}\n"
                 f"source_system: {prov.get('source_system', '-')}")
        net.add_edge(s, o, label=data.get("predicate"), title=title,
                     color=RED if flagged else NEUTRAL_EDGE, width=4 if flagged else 1.2,
                     dashes=data.get("predicate") == "can_use")
    net.set_options(json.dumps(OPTIONS))
    page = net.generate_html(notebook=False)
    # The pyvis template always links Bootstrap from a CDN; it is unused here, so drop it
    # to keep the page fully offline.
    page = re.sub(r"<link[^>]*cdn\.jsdelivr[^>]*/>", "", page, flags=re.S)
    page = re.sub(r"<script[^>]*cdn\.jsdelivr[^>]*>\s*</script>", "", page, flags=re.S)
    page = re.sub(r"<center>\s*<h1>\s*</h1>\s*</center>", "", page)
    page = page.replace("<body>", "<body>" + _legend(), 1)
    page = page.replace("<head>", "<head><title>" + html.escape("Soldado graph") + "</title>", 1)
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
