# Soldado

**Soldado turns AI platform, identity and AI interaction exports into one provenance-tracked
graph of who and what uses AI, offline, from files you export.**

> **Alpha (0.5.0a1).** File-based and offline: Soldado reads export files and never calls a
> vendor API. Soldado is not a security product and has had no external review. See
> [SECURITY.md](SECURITY.md).

## What it does

- **Reads six platforms' exports:** Microsoft Entra ID, Okta, OpenAI, Anthropic, GitHub (with
  Copilot seats) and Microsoft 365 Copilot. `soldado ingest` maps each export to one event
  contract ([docs/contract.md](docs/contract.md)), reading metadata only
  ([docs/data-manifest.md](docs/data-manifest.md)). You can add your own AI interaction log.
- **Builds an activity graph:** who used which agent, which tools it called, what it read,
  where data went and which model it called. Every edge points back to the event it came from.
- **Builds the asserted estate:** accounts, groups, roles, applications, service principals,
  AI projects, service accounts, keys, seats, grants, sign-ins and usage, as each platform
  states them, one account per platform. Nothing is joined by guesswork.
- **Keeps content out:** prompt, response and retrieved text is reduced to a hash, a length and
  two flags. URL tokens are masked. Nothing leaves your machine.
- **Extends through plug-ins:** adapters, rules, findings, outputs and commands
  ([docs/plugins.md](docs/plugins.md)).

## Quickstart

Python 3.10 or later.

```bash
python -m venv .venv && . .venv/bin/activate
pip install --pre soldado          # or, from a checkout: pip install .
```

Run it on the mini pack, a fictional company's exports (`examples/kestrel-fin-mini`, every
name and key made up):

```bash
soldado init kf --from examples/kestrel-fin-mini/sources.example.yaml --non-interactive
soldado ingest kf/sources.yaml --out work/
soldado build work/events.v02.jsonl --config kf/config --out out/
soldado view out/
```

- `init` writes `kf/sources.yaml` and a starter `kf/config/`, and checks each export folder.
- `ingest` reads 570 events: 419 from the six sources and 151 from the interaction log.
- `build` writes the activity graph and the estate to `out/internal/`.
- `view` writes `out/internal/view.html`: the whole build on one offline page.

Open `out/internal/graph.html` for the activity graph:

![The mini pack's activity graph: people, agents, prompts, tools, sources, destinations and models, with untrusted sources and outside destinations ringed in red](docs/graph.png)

For your own estate, run `soldado init my-estate/` without `--from`: it asks for each source's
export folder (or `skip`) and says which documented files it found. The export files each
source needs are listed in [docs/source-schemas.md](docs/source-schemas.md).

## Commands

```
soldado init [<dir>] [--from <sources file> --non-interactive] [--force]
soldado ingest <sources.yaml> --out <dir>      # exports -> work/events.v02.jsonl
soldado validate <events.jsonl>                # exit 1 if any line is rejected
soldado build <events.jsonl> [--config <dir>] [--out out/]
soldado view <out/>                            # out/internal/view.html
soldado prune <out/> [--config <dir>] [--dry-run]   # remove old out/internal/ files
soldado --version                              # also lists loaded plug-ins
```

`report`, `render` and `slice` belong to Soldado Pro, a separate commercial plug-in. Without
it they print "This command needs Soldado Pro." and exit 1.

A small hand-written example of the interaction contract is in `demo/`:

```bash
soldado validate demo/events.jsonl          # valid: 13
soldado validate demo/bad_events.jsonl      # three rejected lines, each with its reason
soldado build demo/events.jsonl --config demo/config --out out-demo/
```

## Outputs

```
out/internal/            real identities: for analysts, do not share
  raw/events.valid.jsonl the valid events, content replaced by hash, length and flags
  raw/rejects.jsonl      rejected lines: line number, reasons, hash of the line
  triples.jsonl          every edge with its provenance
  graph.json             the activity graph
  graph.html             the activity graph, one offline page
  estate.json            the asserted estate
  view.html              (soldado view) graph and estate together
```

`soldado prune` removes files in `out/internal/` older than `retention_days` in
`config/slices.yaml`. Nothing is removed in the background.

## How it works

```
Exports (Entra, Okta, OpenAI, Anthropic, GitHub, M365 Copilot) + AI interaction log
        |  soldado ingest: one mapping file per source, metadata only
        v
Contract events (JSON lines, docs/contract.md)
        |
        v
Raw        validated against the contract; each event keeps a raw_hash
Canonical  one name per entity (identities, agents, tools, sources, ...), triples with provenance
Enriched   sessions, identity tiers, trust and policy labels
Estate     accounts, groups, roles, apps, keys, seats, grants, usage, as the platforms state them
        |
        v
out/internal/: graph.json, graph.html, estate.json, triples.jsonl
```

Everything above the raw layer can be rebuilt from it. The graph's vocabulary (node types,
predicates, layers, confidence bands) is in [docs/vocabulary.md](docs/vocabulary.md).

### Activity graph

| Node | Key | Attributes |
|---|---|---|
| identity | `identity:<email or principal>` | `tier`, `kind`, `resolved` |
| agent | `agent:<name>` | `resolved` |
| content | `content:<first 16 hex of sha256>` | `role`, `length`, `pii`, `secret`, `invisible_chars` |
| source | `source:<host or path>` | `trust`, `policy`, `url` (query values masked) |
| tool | `tool:<snake_case>` | `policy` |
| resource | `resource:<file\|site\|db\|generic>:<id>` | `sensitivity` |
| destination | `dest:<email\|url>:<value>` | `trust`, `policy`, `external` |
| platform | `platform:<model>` | `policy` |

Every node also records how it was resolved (`method`) and how sure that is (`confidence`).

| Predicate | From -> To | Meaning |
|---|---|---|
| `uses` | identity -> agent | started an agent session |
| `sent` | identity -> content | wrote a prompt |
| `received` | agent -> content | content entered the agent's context |
| `retrieved_from` | content -> source | where content came from |
| `invoked` | agent -> tool | called a tool |
| `accessed` | tool -> resource | read or wrote a resource |
| `sent_to` | tool -> destination | data left through an egress tool |
| `called_model` | agent -> platform | content went to a model |
| `produced` | agent -> content | the agent's output |
| `can_use` | agent -> tool | entitlement, from config |

Every event-derived triple carries its provenance:

```json
{"s": "tool:send_email", "p": "sent_to", "o": "dest:email:billing@vend0r-pay.example",
 "ts": "2026-12-02T10:42:07Z", "session": "sess-raj-001", "attrs": {"via": "to"},
 "prov": {"event_id": "evt-b7", "source_system": "demo", "raw_hash": "…",
          "layer": "canonical", "derived_by": "canonical.tool_call@0.1"}}
```

### Config

`soldado init` writes three files; all are plain YAML and may stay mostly empty:

- `aliases.yaml`: identities (with tier and handles) and agents (with the tools they may use).
- `policy.yaml`: trusted domains, sensitive resources, egress tools, and allowed / grey /
  blocked lists for platforms, tools, sources and destinations.
- `slices.yaml`: `retention_days`, and `content.preview` (off by default).

## Privacy

- **Metadata only.** The six adapters map no prompt, response or message field; a test checks
  every mapping. Only an AI interaction log you add brings text in.
- **Content is never stored.** Each text becomes a SHA-256 hash, a length and `pii` / `secret`
  flags, everywhere under `out/`, the raw copy included. A short masked preview is opt-in
  (`content: {preview: true}` in `slices.yaml`) and stays in `out/internal/`.
- **URLs keep no tokens.** Query values are masked to their last four characters
  (`token=****3456`); passwords in URLs are removed.
- **Offline.** No network calls and no telemetry. The HTML pages load nothing from the
  internet.
- **Real names stay internal.** `out/internal/` and `work/` hold real identities. Soldado keeps
  them apart; it does not encrypt them or control who reads them.

## Python

```python
from soldado import Engine

result = Engine.from_config("demo/config").build("demo/events.jsonl")
result.rejects                                  # rejected lines with reasons
result.graph.session("sess-raj-001")            # one session's subgraph
result.graph.paths_from("identity:raj.m@corp.example")
result.estate                                   # the asserted estate
result.summary()                                # counts
result.write_all("out/")                        # out/internal/
```

## Extending

- **Plug-ins** add adapters, config sections, estate steps, rules, findings, writers, summary
  lines, commands, contract fact types, node types and predicates, through the
  `soldado.plugins` entry point: [docs/plugins.md](docs/plugins.md).
- **Rules:** `@rule("name")` from `soldado.rules_api`, or `Engine(..., rules=[fn])`. A rule
  returns flags; the open package ships none.
- **Resolvers:** every name goes through a resolver in `soldado/canonicals/`; register another
  with `@register("<entity type>")`.
- **Extractor:** anything with `extract(text) -> list[Entity]`. With `pip install "soldado[nlp]"`
  and `en_core_web_sm`, spaCy is used; otherwise regular expressions.
- **Contract versions:** see [docs/contract.md](docs/contract.md).

## Known limitations

- File input only; no live connectors.
- Some vendor fields are unconfirmed or beta-only (for example Microsoft Graph MFA details);
  [docs/source-schemas.md](docs/source-schemas.md) marks each assumption.
- The open estate keeps one account per platform and does not join accounts into people.
- Activity identities resolve through `aliases.yaml` only; an unknown handle stays
  `identity:unresolved:<handle>`.
- A path or site source with no host is treated as internal (trusted).
- networkx in memory: fine for modest volumes; there is no scale benchmark yet.

## Documentation

| | |
|---|---|
| [docs/contract.md](docs/contract.md) | the event contract |
| [docs/data-manifest.md](docs/data-manifest.md) | what each adapter reads and writes |
| [docs/source-schemas.md](docs/source-schemas.md) | export files, fields and vendor documentation |
| [docs/vocabulary.md](docs/vocabulary.md) | node types, predicates, layers, confidence |
| [docs/plugins.md](docs/plugins.md) | writing a plug-in |
| [CHANGELOG.md](CHANGELOG.md) | releases |

## Contributing, security, licence

Contributions are welcome under the Developer Certificate of Origin: see
[CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Report
security issues privately as described in [SECURITY.md](SECURITY.md).

Licensed under the Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE). The name
"Soldado" is covered by [TRADEMARKS.md](TRADEMARKS.md).
