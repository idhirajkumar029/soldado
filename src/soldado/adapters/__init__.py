"""Source adapters: export files on disk -> contract v0.2 events.

Read-only by design: every adapter reads files from a folder and never calls a network API.
Each adapter is a `mapping.yaml` (see `mapper.py` for the format). The open package ships six
(`adapters/<source>/mapping.yaml`); plug-ins register more (`Registry.add_adapter`).

`ingest(sources.yaml, out)` runs the adapters named in `sources.yaml` and writes
`events.v02.jsonl` (what `soldado build` reads), `ingest_rejects.jsonl` and
`ingest_summary.json`.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from soldado.adapters.mapper import AdapterResult, Mapping, SourceReject
from soldado.contract import iso_z, parse_ts, validate
from soldado.plugins import Registry, active

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "templates" / "config"

# The open adapters, in build order, with their `soldado init` labels.
PUBLIC_ADAPTERS: tuple[tuple[str, str], ...] = (
    ("entra", "Microsoft Entra ID (Microsoft Graph exports)"),
    ("okta", "Okta (Management API and System Log exports)"),
    ("openai", "OpenAI (Administration and Usage API exports)"),
    ("anthropic", "Anthropic (Admin API and Usage report exports)"),
    ("github", "GitHub (organisation exports)"),
    ("m365_copilot", "Microsoft 365 Copilot (licence details and audit exports)"),
)
# Named in sources.yaml but not built yet: skipped with this note, never an error.
PLANNED: dict[str, str] = {}
EVENTS_FILE = "events.v02.jsonl"
REJECTS_FILE = "ingest_rejects.jsonl"
SUMMARY_FILE = "ingest_summary.json"


def register_builtin(registry: Registry) -> None:
    """The open adapters and the starter config folder (see `soldado.plugins.builtin`)."""
    for name, label in PUBLIC_ADAPTERS:
        registry.add_adapter(name, HERE / name / "mapping.yaml", label)
    registry.add_templates(TEMPLATES)


class _Names(Sequence[str]):
    """The registered adapter names (open adapters, then plug-ins'), read live."""

    def __init__(self, optional_only: bool = False) -> None:
        self.optional_only = optional_only

    def _names(self) -> list[str]:
        return [n for n, spec in active().adapters.items()
                if spec.optional or not self.optional_only]

    def __getitem__(self, index):  # type: ignore[override]
        return self._names()[index]

    def __len__(self) -> int:
        return len(self._names())

    def __contains__(self, name: object) -> bool:
        return name in self._names()

    def __repr__(self) -> str:
        return repr(tuple(self._names()))


# Built adapters, in build order.
ADAPTERS: Sequence[str] = _Names()
# Read only when their folder exists: a missing folder is skipped with a note, not an error.
OPTIONAL: Sequence[str] = _Names(optional_only=True)


class SourcesError(ValueError):
    pass


def mapping(name: str) -> Mapping:
    spec = active().adapters.get(name)
    if spec is None:
        raise SourcesError(f"no adapter called {name!r}; built: {', '.join(ADAPTERS)}")
    return Mapping.load(spec.mapping)


def run_adapter(name: str, folder: str | Path) -> AdapterResult:
    """One adapter over one export folder. Events still lack the as-of time (see ingest)."""
    return mapping(name).run(folder, name)


@dataclass
class IngestResult:
    events: list[dict[str, Any]] = field(default_factory=list)
    rejects: list[SourceReject] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    interactions: int = 0
    as_of: str | None = None

    def summary(self) -> dict[str, Any]:
        return {"as_of": self.as_of, "events": len(self.events), "rejected": len(self.rejects),
                "interactions": self.interactions, "sources": self.sources,
                "skipped": self.skipped}


def read_sources(path: str | Path) -> tuple[dict[str, Path], Path | None, str | None]:
    """sources.yaml -> ({source: folder}, interaction log or None, as_of or None).

    Paths are relative to the sources.yaml file. `skip` (or an empty value) leaves a source
    out."""
    file = Path(path)
    if not file.is_file():
        raise SourcesError(f"sources file not found: {file}")
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SourcesError(f"{file}: not valid YAML ({exc})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sources") or {}, dict):
        raise SourcesError(f"{file}: expected a mapping with `sources:`")
    base = file.parent
    folders: dict[str, Path] = {}
    for name, value in (data.get("sources") or {}).items():
        if value in (None, "", "skip"):
            continue
        if name not in ADAPTERS and name not in PLANNED:
            raise SourcesError(f"{file}: unknown source {name!r}")
        folders[name] = (base / str(value)).resolve()
    interactions = data.get("interactions")
    log = (base / str(interactions)).resolve() if interactions else None
    as_of = data.get("as_of")
    if as_of is not None and parse_ts(str(as_of)) is None:
        raise SourcesError(f"{file}: as_of {as_of!r} is not an ISO-8601 time")
    return folders, log, (iso_z(parse_ts(str(as_of))) if as_of else None)


def ingest(sources_file: str | Path, out_dir: str | Path | None = None) -> IngestResult:
    folders, log, as_of = read_sources(sources_file)
    result = IngestResult()
    mapped: list[tuple[str, dict[str, Any]]] = []
    for name, folder in folders.items():
        if name not in ADAPTERS:
            result.skipped[name] = f"adapter arrives in {PLANNED[name]}"
            continue
        if not folder.is_dir():
            if name in OPTIONAL:
                result.skipped[name] = "optional source: no folder at the given path"
                continue
            raise SourcesError(f"export folder for {name!r} not found: {folder}")
        run = run_adapter(name, folder)
        result.rejects += run.rejects
        result.sources.append(run.summary())
        mapped += [(name, e) for e in run.events]
    # The as-of time: given, else the latest time any export states. Snapshots with no time
    # of their own (groups, roles, members) are taken as true at that time.
    if as_of is None:
        times = [parse_ts(e.get("ts")) for _, e in mapped if e.get("ts")]
        times = [t for t in times if t is not None]
        as_of = iso_z(max(times)) if times else None
    result.as_of = as_of
    counts: dict[str, int] = {}
    for name, event in mapped:
        if "ts" not in event and as_of:
            event["ts"] = as_of
        fname = event.pop("_file", "?")
        reasons = validate(event)
        if reasons:
            result.rejects.append(SourceReject(name, fname, 0,
                                               f"{event.get('event_id')}: {'; '.join(reasons)}"))
            continue
        result.events.append(event)
        counts[name] = counts.get(name, 0) + 1
    for summary in result.sources:
        summary["valid"] = counts.get(summary["source"], 0)
    seen = {e["event_id"] for e in result.events}
    if log is not None:
        if not log.is_file():
            raise SourcesError(f"interaction log not found: {log}")
        for n, line in enumerate(log.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                result.rejects.append(SourceReject("interactions", log.name, n, str(exc)))
                continue
            if isinstance(event, dict) and event.get("event_id") in seen:
                result.rejects.append(SourceReject("interactions", log.name, n,
                                                   "duplicate event_id"))
                continue
            result.events.append(event)  # the build's raw layer validates these
            result.interactions += 1
    if out_dir is not None:
        write(result, out_dir)
    return result


def write(result: IngestResult, out_dir: str | Path) -> list[Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    events, rejects, summary = out / EVENTS_FILE, out / REJECTS_FILE, out / SUMMARY_FILE
    with open(events, "w", encoding="utf-8") as handle:
        for event in result.events:
            handle.write(json.dumps(event, ensure_ascii=False, sort_keys=True) + "\n")
    with open(rejects, "w", encoding="utf-8") as handle:
        for reject in result.rejects:
            handle.write(json.dumps(reject.to_dict(), ensure_ascii=False) + "\n")
    summary.write_text(json.dumps(result.summary(), indent=2, ensure_ascii=False),
                       encoding="utf-8")
    return [events, rejects, summary]
