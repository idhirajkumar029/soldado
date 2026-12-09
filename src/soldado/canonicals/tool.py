"""Tool and platform name normalisation.

Tools: a raw name is first matched against the tools the config already knows, ignoring
case and separators (so `SearchSharePoint` is `search_sharepoint`, not
`search_share_point`); otherwise it is converted to snake_case.
"""

from __future__ import annotations

import re

from soldado.canonicals import CanonicalRef, ResolveContext, register
from soldado.config import Config


def snake_case(value: str) -> str:
    text = value.strip()
    text = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", text)
    text = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", text)
    text = re.sub(r"[^A-Za-z0-9]+", "_", text)
    return text.strip("_").lower() or "unknown"


def squash(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())


@register("tool")
class ToolResolver:
    entity_type = "tool"

    def __init__(self, config: Config) -> None:
        self.known = {squash(name): name for name in config.known_tools()}

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        raw = str(raw_value)
        known = self.known.get(squash(raw))
        if known:
            method = "exact" if raw == known else "known_tool"
            return CanonicalRef(f"tool:{known}", "tool", {"resolved": True}, 1.0, method)
        return CanonicalRef(
            f"tool:{snake_case(raw)}", "tool", {"resolved": False}, 0.5, "snake_case"
        )


@register("platform")
class PlatformResolver:
    entity_type = "platform"

    def __init__(self, config: Config) -> None:
        self.config = config

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        model = str(raw_value).strip().lower()
        provider = model.split("/", 1)[0]
        return CanonicalRef(
            f"platform:{model}", "platform", {"provider": provider}, 1.0, "lowercased"
        )
