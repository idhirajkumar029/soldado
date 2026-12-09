"""Layer 0: read the JSON-lines file, validate each line, keep valid events as received.

`raw_hash` is the hash of each event as received. The copy written under out/ replaces
content text by its facts (`soldado.canonicals.content.stored_event`), so the hash stays the
link back to the input file."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from soldado.contract import iso_z, parse_ts, validate


def raw_hash(obj: dict[str, Any]) -> str:
    canonical = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass
class RawEvent:
    line_no: int
    data: dict[str, Any]
    raw_hash: str
    when: datetime

    @property
    def ts(self) -> str:
        """The timestamp normalised to UTC (`...Z`)."""
        return iso_z(self.when)

    @property
    def event_id(self) -> str:
        return self.data["event_id"]

    def get(self, name: str, default: Any = None) -> Any:
        return self.data.get(name, default)


@dataclass
class Reject:
    line_no: int
    reason: str
    raw: str

    def to_dict(self) -> dict[str, Any]:
        """What out/internal/raw/rejects.jsonl keeps: the line number, the reason and a hash
        of the line, never the line itself (it may hold prompt text). The input file has it."""
        return {"line": self.line_no, "reason": self.reason,
                "sha256": hashlib.sha256(self.raw.encode("utf-8")).hexdigest(),
                "length": len(self.raw)}


@dataclass
class RawLayer:
    events: list[RawEvent] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)

    @property
    def by_id(self) -> dict[str, RawEvent]:
        return {e.event_id: e for e in self.events}


def read_raw(path: str | Path) -> RawLayer:
    layer = RawLayer()
    seen: set[str] = set()
    with open(path, encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            text = line.rstrip("\n")
            if not text.strip():
                continue
            try:
                obj = json.loads(text)
            except json.JSONDecodeError as exc:
                layer.rejects.append(Reject(line_no, f"malformed JSON: {exc.msg}", text))
                continue
            reasons = validate(obj)
            if not reasons and obj["event_id"] in seen:
                reasons = [f"duplicate event_id {obj['event_id']!r}"]
            if reasons:
                layer.rejects.append(Reject(line_no, "; ".join(reasons), text))
                continue
            seen.add(obj["event_id"])
            when = parse_ts(obj["ts"])
            assert when is not None  # validated above
            layer.events.append(RawEvent(line_no, obj, raw_hash(obj), when))
    return layer
