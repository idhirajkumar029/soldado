# Changelog

All notable changes are recorded here. Version numbers follow PEP 440.

## Unreleased

### Added

- Mapping files: `each` may be a list of paths, going down one list per path; `^^name` reads
  the parent's parent (any number of `^`); `each_if` keeps the elements a named transform
  accepts. Existing mappings are unchanged.

## 0.5.0a1

First public release, under the Apache License 2.0.

### Added

- Adapters for six platforms' exports: Microsoft Entra ID, Okta, OpenAI, Anthropic, GitHub
  (with Copilot seats) and Microsoft 365 Copilot. Each is a mapping file that reads metadata
  only; `docs/data-manifest.md` lists every field read.
- The event contract, versions 0.1 (AI interactions) and 0.2 (estate facts):
  `docs/contract.md`.
- The activity graph (raw, canonical and enriched layers, with provenance on every triple) and
  the asserted estate (one account per platform).
- Commands: `init`, `ingest`, `validate`, `build`, `view`, `prune`. `--version` lists loaded
  plug-ins.
- The plug-in interface (`soldado.plugins` entry point): adapters, config sections, checks,
  estate steps, rules, finding steps, writers, summary lines, commands, contract fact types,
  node types and predicates, output loaders and view decorators. `docs/plugins.md`.
- The Kestrel Fin mini pack (`examples/kestrel-fin-mini`): synthetic exports for the six
  sources and an AI interaction log.

### Privacy

- Content text is never stored under `out/`: each text is a hash, a length and `pii` /
  `secret` flags, in the raw copy too. Masked previews are opt-in (`content.preview`).
- URL query and fragment values are masked to their last four characters.
- Rejected lines are recorded by line number, reasons and hash, not by their text.
