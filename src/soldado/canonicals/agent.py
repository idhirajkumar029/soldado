"""Agent name resolution: declared aliases first, then a slug of the raw name."""

from __future__ import annotations

import re

from soldado.canonicals import CanonicalRef, ResolveContext, register
from soldado.config import Config


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-") or "unknown"


@register("agent")
class AgentResolver:
    entity_type = "agent"

    def __init__(self, config: Config) -> None:
        self.index: dict[str, str] = {}
        for name, entry in config.agents.items():
            self.index[str(name).strip().lower()] = name
            for alias in entry.get("aliases") or []:
                self.index[str(alias).strip().lower()] = name

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        handle = str(raw_value).strip().lower()
        if handle in self.index:
            name = self.index[handle]
            method = "exact" if handle == name.lower() else "alias"
            return CanonicalRef(f"agent:{name}", "agent", {"resolved": True}, 1.0, method)
        return CanonicalRef(
            f"agent:{slugify(handle)}", "agent", {"resolved": False}, 0.5, "slugified"
        )
