"""`soldado init`: write a `sources.yaml` and a starter `config/` folder.

Nothing here reads a vendor API or a secret: it asks where export folders are, checks which of
the documented export files each folder holds, and writes paths. Existing files are never
overwritten unless asked.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from soldado.adapters import ADAPTERS, PLANNED, SourcesError, mapping
from soldado.plugins import active


class _Labels(Mapping[str, str]):
    """`soldado init` labels of the registered adapters, read live from the registry."""

    def _labels(self) -> dict[str, str]:
        return {name: spec.label for name, spec in active().adapters.items()}

    def __getitem__(self, name: str) -> str:
        return self._labels()[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._labels())

    def __len__(self) -> int:
        return len(self._labels())


LABELS: Mapping[str, str] = _Labels()
SKIP = "skip"


@dataclass
class FolderCheck:
    source: str
    folder: Path
    exists: bool
    present: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    def describe(self) -> str:
        if not self.exists:
            return f"{self.source}: folder not found ({self.folder}); ingest fails until it exists"
        text = f"{self.source}: {len(self.present)} of {len(self.present) + len(self.missing)} " \
               "export files found"
        if self.missing:
            text += f" (missing: {', '.join(self.missing)})"
        return text


def check_folder(source: str, folder: str | Path) -> FolderCheck:
    """Which of the export files the source's mapping reads are in `folder`."""
    path = Path(folder)
    files = sorted(mapping(source).files)
    if not path.is_dir():
        return FolderCheck(source, path, False, [], files)
    present = [f for f in files if (path / f).is_file()]
    return FolderCheck(source, path, True, present, [f for f in files if f not in present])


def read_start(path: str | Path) -> tuple[dict[str, Path | None], Path | None, Any]:
    """An existing sources file -> ({source: absolute folder or None}, interactions, as_of).

    Paths are resolved against that file, so they stay right when written elsewhere."""
    file = Path(path)
    try:
        data = yaml.safe_load(file.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise SourcesError(f"{file}: not valid YAML ({exc})") from exc
    if not isinstance(data, dict) or not isinstance(data.get("sources") or {}, dict):
        raise SourcesError(f"{file}: expected a mapping with `sources:`")
    base = file.resolve().parent
    sources: dict[str, Path | None] = {}
    for name, value in (data.get("sources") or {}).items():
        if name not in ADAPTERS and name not in PLANNED:
            raise SourcesError(f"{file}: unknown source {name!r}")
        sources[name] = None if value in (None, "", SKIP) else (base / str(value)).resolve()
    log = data.get("interactions")
    return sources, (base / str(log)).resolve() if log else None, data.get("as_of")


def _rel(path: Path, base: Path) -> str:
    """Relative to the sources file when inside its folder, else absolute."""
    try:
        return os.path.relpath(path, base) if path.is_relative_to(base) else str(path)
    except ValueError:  # another drive on Windows
        return str(path)


def sources_text(target: Path, sources: dict[str, Path | None],
                 interactions: Path | None = None, as_of: Any = None) -> str:
    base = target.resolve()
    lines = ["# Written by `soldado init`. Paths are relative to this file.",
             "# Each source is a folder of export files; no adapter makes network calls.",
             "# `skip` leaves a source out. Then run:",
             "#   soldado ingest sources.yaml --out work/",
             "#   soldado build work/events.v02.jsonl --config config/ --out out/",
             "sources:"]
    for name in list(ADAPTERS) + [n for n in sources if n not in ADAPTERS]:
        if name not in sources and name not in ADAPTERS:
            continue
        folder = sources.get(name)
        value = _rel(folder, base) if folder else SKIP
        note = LABELS.get(name) or f"adapter arrives in {PLANNED.get(name, 'a later version')}"
        lines.append(f"  {name}: {json.dumps(value)}    # {note}")
    if interactions:
        lines.append(f"interactions: {json.dumps(_rel(interactions, base))}")
    else:
        lines.append("# interactions: logs/events.jsonl   # optional v0.1 AI interaction log")
    if as_of:
        lines.append(f"as_of: {json.dumps(str(as_of))}")
    return "\n".join(lines) + "\n"


def write_config(config_dir: Path) -> list[Path]:
    """Copy the starter config files that are not there yet. Returns the files written.
    The open package's starters come first; a plug-in's file of the same name replaces it."""
    config_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for rel, template in active().template_files().items():
        target = config_dir / rel
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
            written.append(target)
    return written
