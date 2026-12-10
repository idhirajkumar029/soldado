"""Identity resolution: declared aliases first, then email normalisation."""

from __future__ import annotations

import re

from soldado.canonicals import CanonicalRef, ResolveContext, register
from soldado.config import Config

EMAIL = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")


@register("identity")
class IdentityResolver:
    entity_type = "identity"

    def __init__(self, config: Config) -> None:
        self.config = config
        self.index: dict[str, str] = {}
        for key, entry in config.identities.items():
            self.index[key] = key
            for alias in entry.get("aliases") or []:
                self.index[str(alias).strip().lower()] = key

    def resolve(self, raw_value: str, context: ResolveContext) -> CanonicalRef:
        handle = str(raw_value).strip().lower()
        if handle in self.index:
            key = self.index[handle]
            entry = self.config.identities[key]
            method = "exact" if handle == key else "alias"
            return CanonicalRef(
                f"identity:{key}", "identity",
                {"kind": entry.get("kind", "human"), "resolved": True}, 1.0, method,
            )
        if EMAIL.match(handle):
            return CanonicalRef(
                f"identity:{handle}", "identity", {"resolved": True}, 0.9, "email_normalised"
            )
        return CanonicalRef(
            f"identity:unresolved:{handle}", "identity", {"resolved": False}, 0.5, "unresolved"
        )
