"""The adapter engine: a declarative mapping file turns export records into contract events.

An adapter is a folder with `mapping.yaml` (source field -> contract field) and, at most, a few
named transforms. The engine reads every export file the mapping names, from disk only: no
adapter ever calls an API.

Mapping file shape::

    platform: entra
    files:
      users.json:                       # file name inside the export folder
        records: value                  # where the list is: a key, "." (the file is the list),
                                        # "*" (a dict of lists) or "*.data" (a dict of wrappers)
        emit:
          - type: entity_snapshot       # contract v0.2 event type
            id: [id]                    # source fields that make the event id unique
            ts: createdDateTime         # time field; `null` = the export's as-of time
            each: owners                # optional: one event per element of this list
                                        # (a list of paths goes down one list per path:
                                        # each: [resourceSpans, scopeSpans, spans])
            each_when: {skuPartNumber: X}   # optional: only elements with these values
            each_if: name               # optional: a named transform; keep elements it
                                        # returns true for
            when: {type: api_key.created}   # optional: only records with these values
                                            # (a list means "any of these")
            set: {entity_type: account}     # constant contract fields
            map:                        # contract field: source field (or {from, as})
              entity_id: id
              attrs.upn: userPrincipalName

Paths are dotted (`actor.session.user.email`); a key that itself contains dots
(`service_account.created`) is matched whole. Inside `each`, `^name` reads the parent record,
`^^name` its parent, and so on up; `$key` is the dict key the record was listed under. A
mapped field that is missing is left out; the contract then rejects the event if that field
was required, with the reason.

Files are JSON, JSON Lines (`.jsonl`) or CSV with a header row (`.csv`, every value a string).
"""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from soldado.contract import iso_z, parse_ts, validate

CONTRACT_VERSION = "0.2"
MISSING = object()


class Ancestors(tuple):
    """The records above the one being mapped, nearest first (`^` is the first, `^^` the
    second). A plain record passed as `parent` stands for a chain of one."""


# --------------------------------------------------------------------------- transforms
def _unix(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return iso_z(datetime.fromtimestamp(value, tz=timezone.utc))


def _unix_ms(value: Any) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return iso_z(datetime.fromtimestamp(value / 1000, tz=timezone.utc))


def _iso(value: Any) -> str | None:
    parsed = parse_ts(value)
    return iso_z(parsed) if parsed else None


def _last4(value: Any) -> str | None:
    """Only the last four characters of a secret or redacted key ever leave the adapter."""
    if not isinstance(value, str) or len(value) < 4:
        return None
    return value[-4:]


def _split(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, list):
        return [str(v) for v in value]
    return [part for part in str(value).split() if part]


def _lower(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


def _ids(value: Any) -> list[str] | None:
    """`[{"id": ...}, ...]` -> `["...", ...]`."""
    if not isinstance(value, list):
        return None
    return [str(v["id"]) for v in value if isinstance(v, dict) and v.get("id")]


def _not_null(value: Any) -> bool:
    return value is not None


def _entra_credentials(value: Any) -> list[dict[str, Any]] | None:
    """Client secrets and certificates by id and dates only. `hint` (the secret's first
    characters) is dropped on purpose."""
    if not isinstance(value, list):
        return None
    keep = ("keyId", "displayName", "startDateTime", "endDateTime")
    return [{k: c.get(k) for k in keep} for c in value if isinstance(c, dict)]


# Microsoft Graph application permissions by appRoleId (unconfirmed ids, see
# docs/source-schemas.md). Used only when an export has no `appRoleValue`.
GRAPH_APP_ROLES = {
    "75359482-378d-4052-8f01-80520e7db3cd": "Files.ReadWrite.All",
    "e2a3a72e-5f79-4c64-b1b1-878b674786c9": "Mail.ReadWrite",
    "01d4889c-1287-42c6-ac1f-5d1e02578ef6": "Files.Read.All",
    "332a536c-c7ef-4017-ab91-336970924f0d": "Sites.Read.All",
}


def _app_role_scopes(record: Any) -> list[str] | None:
    if not isinstance(record, dict):
        return None
    if record.get("appRoleValue"):
        return [str(record["appRoleValue"])]
    role = str(record.get("appRoleId") or "")
    return [GRAPH_APP_ROLES.get(role, f"appRoleId:{role}")] if role else None


def _auth_methods(value: Any) -> list[str] | None:
    if not isinstance(value, list):
        return None
    return [str(d.get("authenticationMethod")) for d in value
            if isinstance(d, dict) and d.get("succeeded")]


TRANSFORMS: dict[str, Callable[[Any], Any]] = {
    "unix": _unix, "unix_ms": _unix_ms, "iso": _iso, "last4": _last4, "split": _split,
    "lower": _lower, "ids": _ids, "str": lambda v: None if v is None else str(v),
    "not_null": _not_null, "entra_credentials": _entra_credentials,
    "app_role_scopes": _app_role_scopes, "auth_methods": _auth_methods,
    "list": lambda v: v if isinstance(v, list) else ([] if v is None else [v]),
}


def transform(name: str) -> Callable[[Any], Any]:
    """A named transform: the open ones above, then those plug-ins registered."""
    fn = TRANSFORMS.get(name)
    if fn is None:
        from soldado.plugins import active

        fn = active().transforms.get(name)
    if fn is None:
        raise KeyError(name)
    return fn


# --------------------------------------------------------------------------- results
@dataclass
class SourceReject:
    source: str
    file: str
    record: int
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"source": self.source, "file": self.file, "record": self.record,
                "reason": self.reason}


@dataclass
class AdapterResult:
    source: str
    events: list[dict[str, Any]] = field(default_factory=list)
    rejects: list[SourceReject] = field(default_factory=list)
    ignored: int = 0
    files_read: list[str] = field(default_factory=list)
    files_missing: list[str] = field(default_factory=list)
    files_unknown: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {"source": self.source, "events": len(self.events),
                "rejected": len(self.rejects), "ignored": self.ignored,
                "files_read": self.files_read, "files_missing": self.files_missing,
                "files_not_mapped": self.files_unknown}


# --------------------------------------------------------------------------- engine
def get(record: Any, path: str, parent: Any = None, key: str | None = None) -> Any:
    """Read a dotted path. Returns MISSING when any step is absent."""
    if path == "$key":
        return key if key is not None else MISSING
    if path.startswith("^"):
        ups = len(path) - len(path.lstrip("^"))
        chain = parent if isinstance(parent, Ancestors) else (
            Ancestors((parent,)) if parent is not None else Ancestors())
        return get(chain[ups - 1], path[ups:] or ".") if ups <= len(chain) else MISSING
    if path == ".":
        return record
    current = record
    rest = path
    while rest:
        if not isinstance(current, dict):
            return MISSING
        if rest in current:  # a key that contains dots, or the last step
            return current[rest]
        head, _, tail = rest.partition(".")
        # A key with dots inside a longer path: try the longest key that matches.
        matched = None
        parts = rest.split(".")
        for n in range(len(parts) - 1, 0, -1):
            candidate = ".".join(parts[:n])
            if candidate in current:
                matched = candidate
                tail = ".".join(parts[n:])
                break
        if matched is None:
            if head not in current:
                return MISSING
            matched = head
        current = current[matched]
        rest = tail
    return current


def _value(spec: Any, record: Any, parent: Any, key: str | None) -> Any:
    if isinstance(spec, dict):
        value = get(record, spec["from"], parent, key)
        if value is MISSING:
            # A value map's default also stands for a missing field.
            return spec["default"] if "map" in spec and "default" in spec else MISSING
        if "map" in spec:
            return spec["map"].get(value, spec.get("default", value))
        return transform(spec["as"])(value) if "as" in spec else value
    return get(record, spec, parent, key)


def _put(event: dict[str, Any], dotted: str, value: Any) -> None:
    target = event
    parts = dotted.split(".")
    for part in parts[:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = value


def _records(doc: Any, where: str) -> list[tuple[Any, str | None]]:
    """The list of records in a file, each with the dict key it was listed under."""
    if where == ".":
        return [(r, None) for r in doc] if isinstance(doc, list) else []
    if where.startswith("*"):
        inner = where[2:] if where.startswith("*.") else ""
        out: list[tuple[Any, str | None]] = []
        if isinstance(doc, dict):
            for k, value in doc.items():
                rows = get(value, inner) if inner else value
                if isinstance(rows, list):
                    out += [(r, k) for r in rows]
        return out
    rows = get(doc, where)
    return [(r, None) for r in rows] if isinstance(rows, list) else []


def _load(path: Path) -> Any:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix == ".csv":
        return [dict(row) for row in csv.DictReader(io.StringIO(text))]
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return json.loads(text)


def _matches(record: Any, when: dict[str, Any]) -> bool:
    """Every `when` field equals its value, or is one of them when the value is a list."""
    for name, want in when.items():
        value = get(record, name)
        if isinstance(want, list) and not isinstance(value, list):
            if value not in want:
                return False
        elif value != want:
            return False
    return True


class Mapping:
    def __init__(self, spec: dict[str, Any]) -> None:
        self.platform: str = spec["platform"]
        self.files: dict[str, dict[str, Any]] = spec.get("files") or {}

    @classmethod
    def load(cls, path: str | Path) -> Mapping:
        return cls(yaml.safe_load(Path(path).read_text(encoding="utf-8")))

    def run(self, folder: str | Path, source: str | None = None) -> AdapterResult:
        base = Path(folder)
        name = source or self.platform
        result = AdapterResult(name)
        known = set(self.files)
        if base.is_dir():
            result.files_unknown = sorted(p.name for p in base.iterdir()
                                          if p.is_file() and p.name not in known)
        for fname, fspec in self.files.items():
            path = base / fname
            if not path.is_file():
                result.files_missing.append(fname)
                continue
            result.files_read.append(fname)
            try:
                doc = _load(path)
            except (json.JSONDecodeError, UnicodeDecodeError, csv.Error) as exc:
                result.rejects.append(SourceReject(name, fname, 0, f"unreadable file: {exc}"))
                continue
            rows = _records(doc, fspec.get("records", "."))
            if not rows:
                result.rejects.append(SourceReject(
                    name, fname, 0, f"no records at {fspec.get('records', '.')!r}: the file "
                    "does not have the documented shape"))
                continue
            for index, (record, key) in enumerate(rows, start=1):
                self._record(result, fname, index, record, key, fspec["emit"])
        return result

    def _record(self, result: AdapterResult, fname: str, index: int, record: Any,
                key: str | None, emits: list[dict[str, Any]]) -> None:
        if not isinstance(record, dict):
            result.rejects.append(SourceReject(result.source, fname, index,
                                               "record is not an object"))
            return
        used = False
        for espec in emits:
            if not _matches(record, espec.get("when") or {}):
                continue
            used = True
            if "each" in espec:
                paths = espec["each"] if isinstance(espec["each"], list) else [espec["each"]]
                each_when = espec.get("each_when") or {}
                each_if = transform(espec["each_if"]) if espec.get("each_if") else None
                count = 0
                for item, above in self._descend(result, fname, index, record, key, paths,
                                                 Ancestors((record,)),
                                                 bool(espec.get("each_optional"))):
                    count += 1  # numbers every element, kept or not, so ids stay stable
                    if not _matches(item, each_when) or (each_if and not each_if(item)):
                        continue
                    self._emit(result, fname, index, item, above, key, espec, count)
            else:
                self._emit(result, fname, index, record, None, key, espec, None)
        if not used:
            result.ignored += 1

    def _descend(self, result: AdapterResult, fname: str, index: int, record: Any,
                 key: str | None, paths: list[str], above: Ancestors, optional: bool):
        """Every element at the end of `paths` (one list per path), each with the records
        above it, nearest first."""
        items = get(record, paths[0], None, key)
        if not isinstance(items, list):
            if not optional:
                result.rejects.append(SourceReject(
                    result.source, fname, index, f"'{paths[0]}' is not a list"))
            return
        for item in items:
            if len(paths) == 1:
                yield item, above
            elif isinstance(item, dict):
                yield from self._descend(result, fname, index, item, key, paths[1:],
                                         Ancestors((item,) + tuple(above)), optional)

    def _emit(self, result: AdapterResult, fname: str, index: int, record: Any, parent: Any,
              key: str | None, espec: dict[str, Any], n: int | None) -> None:
        if not isinstance(record, dict):
            record = {"value": record}
        parts = []
        for part in espec.get("id") or []:
            value = _value(part, record, parent, key)
            if value is MISSING or value is None or value == "":  # a blank CSV cell too
                result.rejects.append(SourceReject(
                    result.source, fname, index, f"no '{part}' to identify the record"))
                return
            parts.append(str(value))
        if not parts:
            parts = [str(index)]
        if n is not None and not espec.get("id"):
            parts.append(str(n))
        stem = Path(fname).stem
        event: dict[str, Any] = {
            "contract_version": CONTRACT_VERSION,
            "event_id": f"{result.source}:{stem}:{'/'.join(parts)}",
            "type": espec["type"],
            "source_system": result.source,
        }
        event["platform"] = self.platform
        for name, value in (espec.get("set") or {}).items():
            _put(event, name, value)
        ts_spec = espec.get("ts")
        if ts_spec is not None:
            when = _value(ts_spec, record, parent, key)
            if when is MISSING or when is None:
                result.rejects.append(SourceReject(
                    result.source, fname, index, f"no time in '{ts_spec}'"))
                return
            event["ts"] = when if not isinstance(ts_spec, str) else _iso(when) or when
        for target, spec in (espec.get("map") or {}).items():
            value = _value(spec, record, parent, key)
            if value is MISSING or value is None:
                continue
            _put(event, target, value)
        event["_file"] = fname
        result.events.append(event)


def finish(events: list[dict[str, Any]], as_of: str) -> list[dict[str, Any]]:
    """Give snapshot events with no time the export's as-of time, and drop helper fields."""
    for event in events:
        event.setdefault("ts", as_of)
        event.pop("_file", None)
    return events


def check(events: list[dict[str, Any]], source: str) -> tuple[list[dict[str, Any]],
                                                              list[SourceReject]]:
    """Run the contract over mapped events; the ones that fail become rejects."""
    good, bad = [], []
    for n, event in enumerate(events, start=1):
        reasons = validate(event)
        if reasons:
            bad.append(SourceReject(source, event.get("_file", "?"), n,
                                    f"{event.get('event_id')}: {'; '.join(reasons)}"))
        else:
            good.append(event)
    return good, bad
