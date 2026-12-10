"""`soldado view <out>`: one offline page of the whole build, for analysts (internal only).

Self-contained like `graph.html` (vis-network inlined, no CDN). It shows the estate graph and
the AI-session graph together: `identity:<email>` joins `person:<email>` through the
documented legacy alias.

- nodes coloured by type, labelled with real names (this is why it is internal only);
- flagged nodes filled by tier (urgent #d62728, highlighted #ff7f0e, normal #e6b800),
  unflagged nodes faded;
- edges solid, dashed or dotted by link band (asserted and observed edges solid); blue for
  authority, dark grey for activity; hover shows predicate, kind, confidence and clues;
- filters: business unit, tier, flagged only; a legend for tiers and line styles;
- plug-ins may change a node's label, border and hover text (`Registry.add_view_decorator`).
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from pyvis.network import Network

from soldado.outputs import BuildOutputs
from soldado.plugins import active
from soldado.vocabulary import legacy_alias, line_style

TIER_FILL = {"urgent_review_needed": "#d62728", "highlighted": "#ff7f0e", "normal": "#e6b800"}
TIER_NAMES = {"urgent_review_needed": "Urgent review needed", "highlighted": "Highlighted",
              "normal": "Normal"}
LAYER_COLOUR = {"authority": "#1f77b4", "activity": "#444444"}
TYPE_COLOUR = {
    "person": "#4e79a7", "identity": "#4e79a7", "account": "#8cb2d9", "group": "#a0cbe8",
    "role": "#86bcb6", "application": "#9c6ade", "agent": "#9c6ade", "service_account": "#c5a3e8",
    "ai_project": "#d4a6c8", "credential": "#59a14f", "seat": "#8cd17d", "model": "#b07aa1",
    "platform": "#b07aa1", "tool": "#f28e2b", "resource": "#76b7b2", "source": "#59a14f",
    "destination": "#edc948", "content": "#bab0ac", "policy": "#e15759",
}
FADED = "#e8e8e8"
DASHES = {"solid": False, "dashed": [8, 6], "dotted": [2, 5]}
HIDDEN_ATTRS = {"type", "usage_daily", "usage_hourly", "credentials", "aliases", "sha256",
                "event_id", "include", "exclude"}


def decorations(key: str, attrs: dict[str, Any]) -> dict[str, Any]:
    """What the plug-ins' view decorators say about one node (later ones win; titles and
    hidden attributes add up)."""
    out: dict[str, Any] = {"title": [], "hide": set()}
    for deco in active().view_decorators:
        got = deco.node(key, attrs) or {}
        for name in ("label", "border"):
            if got.get(name):
                out[name] = got[name]
        out["title"] += list(got.get("title") or [])
        out["hide"] |= set(got.get("hide") or [])
    return out


def _label(out: BuildOutputs, key: str, attrs: dict[str, Any]) -> str:
    name = attrs.get("name")
    if key.startswith("person:"):
        return str(name or key.split(":", 1)[1])
    if key.startswith("cred:") and attrs.get("last4"):
        return f"{name or 'key'} …{attrs['last4']}"
    if name:
        return str(name)
    return key.split(":", 2)[-1] if key.count(":") >= 2 else key.split(":", 1)[-1]


def _title(key: str, attrs: dict[str, Any], extra: list[str], hide: set[str]) -> str:
    lines = [key, f"type: {attrs.get('type')}"]
    for name, value in attrs.items():
        if name in HIDDEN_ATTRS or name in hide or value in (None, "", [], {}):
            continue
        text = json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) \
            else str(value)
        lines.append(f"{name}: {text[:160]}")
    return "\n".join(lines + extra)


def _edge_title(e: dict[str, Any]) -> str:
    lines = [f"predicate: {e.get('predicate')}", f"kind: {e.get('kind')}",
             f"layer: {e.get('layer')}", f"confidence: {e.get('confidence', 1.0)}",
             f"band: {e.get('band')}", f"source: {e.get('source')}"]
    for clue in e.get("clues") or []:
        weight = f" ({clue['weight']:.2f})" if isinstance(clue.get("weight"), float) else ""
        lines.append(f"clue: {clue.get('clue')}{weight} {clue.get('evidence', '')}".rstrip())
    if e.get("ts") or e.get("valid_from"):
        lines.append(f"time: {e.get('ts') or e.get('valid_from')}")
    return "\n".join(lines)


def _style(e: dict[str, Any]) -> Any:
    if e.get("kind") != "derived":
        return False
    return DASHES.get(line_style(str(e.get("band"))) or "dotted", [2, 5])


def _legend(units: list[str]) -> str:
    tiers = "".join(f'<span class="sw" style="background:{c}"></span>{TIER_NAMES[t]} '
                    for t, c in TIER_FILL.items())
    def sample(name: str, dash: Any) -> str:
        pattern = "" if dash is False else f'stroke-dasharray="{dash[0]},{dash[1]}"'
        return (f'<svg width="34" height="10"><line x1="0" y1="5" x2="34" y2="5" '
                f'stroke="#444" stroke-width="2" {pattern}/></svg>{name} ')

    lines = "".join(sample(name, d) for name, d in (
        ("solid: asserted, observed or confirmed", False),
        ("dashed: probable", DASHES["dashed"]), ("dotted: possible", DASHES["dotted"])))
    layers = "".join(f'<span class="sw" style="background:{c}"></span>{n} '
                     for n, c in LAYER_COLOUR.items())
    extra = "".join(f"<div>{d.legend}</div>" for d in active().view_decorators if d.legend)
    options = "".join(f'<option value="{html.escape(u)}">{html.escape(u)}</option>'
                      for u in units)
    tier_opts = "".join(f'<option value="{t}">{TIER_NAMES[t]}</option>' for t in TIER_FILL)
    return (
        "<style>#soldado-panel{position:fixed;top:10px;left:10px;z-index:10;background:#fff;"
        "border:1px solid #ddd;border-radius:6px;padding:8px 10px;font:12px sans-serif;"
        "max-width:560px}#soldado-panel .sw{display:inline-block;width:11px;height:11px;"
        "border-radius:50%;margin:0 4px 0 8px;vertical-align:middle}"
        "#soldado-panel select{font:12px sans-serif;margin-right:8px}</style>"
        '<div id="soldado-panel"><div style="font-weight:600;margin-bottom:4px">Soldado view'
        " (internal: real names)</div>"
        f"<div>Tier: {tiers}</div><div>Layer: {layers}</div><div>{lines}</div>"
        f"{extra}"
        '<div style="margin-top:6px">Business unit <select id="f-bu"><option value="">all'
        f"</option>{options}</select> Tier <select id=\"f-tier\"><option value=\"\">all"
        f'</option>{tier_opts}</select><label><input type="checkbox" id="f-flagged"> flagged'
        " only</label></div></div>"
    )


FILTER_JS = """
<script>
(function () {
  function apply() {
    var bu = document.getElementById('f-bu').value;
    var tier = document.getElementById('f-tier').value;
    var only = document.getElementById('f-flagged').checked;
    var updates = [];
    nodes.get().forEach(function (n) {
      var show = true;
      if (bu && (n.bu || []).indexOf(bu) < 0) { show = false; }
      if (tier && n.tier !== tier) { show = false; }
      if (only && !n.tier) { show = false; }
      updates.push({id: n.id, hidden: !show});
    });
    nodes.update(updates);
  }
  ['f-bu', 'f-tier', 'f-flagged'].forEach(function (id) {
    document.getElementById(id).addEventListener('change', apply);
  });
})();
</script>
"""


def write_view(out: BuildOutputs, path: str | Path | None = None) -> Path:
    target = Path(path) if path else out.base / "internal" / "view.html"
    est = out.estate
    tiers = out.node_tiers()
    net = Network(height="100vh", width="100%", directed=True, cdn_resources="in_line",
                  bgcolor="#ffffff")
    nodes: dict[str, dict[str, Any]] = {}
    for key in est.nodes():
        nodes[key] = est.attrs(key)
    for key, attrs in out.activity_nodes().items():
        merged = legacy_alias(key)
        nodes.setdefault(merged, {})
        for name, value in attrs.items():
            nodes[merged].setdefault(name, value)
    units: set[str] = set()
    for key, attrs in sorted(nodes.items()):
        ntype = attrs.get("type") or "unknown"
        tier = tiers.get(key)
        bu = out.units(key)
        units.update(bu)
        colour = TIER_FILL[tier] if tier else TYPE_COLOUR.get(ntype, "#cccccc")
        deco = decorations(key, attrs)
        border = deco.get("border") or TYPE_COLOUR.get(ntype, "#999999")
        net.add_node(key, label=deco.get("label") or _label(out, key, attrs),
                     title=_title(key, attrs, deco["title"], deco["hide"]),
                     font={"color": "#222222" if tier else "#777777"},
                     borderWidth=3 if tier or deco.get("border") else 1,
                     size=26 if tier else 14,
                     shape="dot", tier=tier, bu=bu, group=ntype)
        # pyvis drops `color` when `group` is given, so set it on the node afterwards.
        net.node_map[key]["color"] = {"background": colour if tier else FADED,
                                      "border": border}
    for e in est.edges():
        if e.get("band") == "none":
            continue
        net.add_edge(e["s"], e["o"], title=_edge_title(e), dashes=_style(e),
                     color=LAYER_COLOUR.get(e.get("layer"), "#999999"), width=1.6,
                     label=e.get("predicate"))
    for e in out.activity_edges():
        net.add_edge(legacy_alias(e["s"]), legacy_alias(e["o"]), title=_edge_title(e),
                     dashes=False, color=LAYER_COLOUR[e["layer"]], width=1.0,
                     label=e.get("predicate"))
    net.set_options(json.dumps({
        "physics": {"solver": "forceAtlas2Based",
                    "forceAtlas2Based": {"gravitationalConstant": -70, "springLength": 130},
                    "stabilization": {"enabled": True, "iterations": 500}},
        "edges": {"arrows": {"to": {"enabled": True, "scaleFactor": 0.5}},
                  "smooth": {"type": "dynamic"}, "font": {"size": 9, "align": "middle"}},
        "nodes": {"font": {"size": 12}},
        "interaction": {"hover": True, "tooltipDelay": 100}}))
    page = net.generate_html(notebook=False)
    page = re.sub(r"<link[^>]*cdn\.jsdelivr[^>]*/>", "", page, flags=re.S)
    page = re.sub(r"<script[^>]*cdn\.jsdelivr[^>]*>\s*</script>", "", page, flags=re.S)
    page = re.sub(r"<center>\s*<h1>\s*</h1>\s*</center>", "", page)
    page = page.replace("<body>", "<body>" + _legend(sorted(units)), 1)
    page = page.replace("</body>", FILTER_JS + "</body>", 1)
    page = page.replace("<head>", "<head><title>Soldado view</title>", 1)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(page, encoding="utf-8")
    return target
