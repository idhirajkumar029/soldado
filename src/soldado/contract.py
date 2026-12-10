"""The event contract: the one input shape the core understands.

Every event names its `contract_version`. Supporting a new version is one line: add it to
SUPPORTED_CONTRACT_VERSIONS (and give any new event types their entries below).

Version 0.1 covers AI interactions (sign-in, agent session, prompt, retrieval, tool call,
response). Version 0.2 accepts every 0.1 event unchanged and adds facts about the estate
(see docs/contract.md): snapshots, grants, ownership, membership, policies,
AI usage and data access. Plug-ins add their own fact types and enumerated values
(`Registry.add_event_type`, `Registry.add_enum_values`).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

SUPPORTED_CONTRACT_VERSIONS: frozenset[str] = frozenset({"0.1", "0.2"})

# v0.1: AI interaction events, always inside a session.
V01_EVENT_TYPES = frozenset(
    {"signin", "agent_session", "prompt", "retrieval", "tool_call", "response"}
)
# v0.2 adds facts from identity and AI-platform exports. These describe the estate (who
# owns, may do or used what), so they need no `session`.
V02_EVENT_TYPES = frozenset(
    {"entity_snapshot", "grant", "ownership", "membership", "policy_snapshot", "ai_usage",
     "data_access"}
)
EVENT_TYPES = V01_EVENT_TYPES | V02_EVENT_TYPES
EVENT_TYPES_BY_VERSION: dict[str, frozenset[str]] = {
    "0.1": V01_EVENT_TYPES,
    "0.2": EVENT_TYPES,
}

# Required on every event.
REQUIRED_COMMON = ("contract_version", "event_id", "ts", "type", "source_system")
# Also required on every v0.1 type (an interaction always has an actor and a session).
REQUIRED = REQUIRED_COMMON + ("session", "actor")

# At least one of these is required (Anthropic's usage report counts tokens, not requests).
ONE_OF_BY_TYPE: dict[str, tuple[str, ...]] = {
    "ai_usage": ("requests", "tokens_in", "tokens_out"),
}

# Fields required only for some event types.
REQUIRED_BY_TYPE: dict[str, tuple[str, ...]] = {
    "signin": (),
    "agent_session": ("agent",),
    "prompt": ("agent", "content"),
    "retrieval": ("agent", "content", "source"),
    "tool_call": ("agent", "tool"),
    "response": ("agent", "content"),
    # v0.2
    "entity_snapshot": ("platform", "entity_type", "entity_id"),
    "grant": ("platform", "grantee", "grant_type", "scopes"),
    "ownership": ("platform", "subject", "owner", "relation"),
    "membership": ("platform", "member", "container", "relation"),
    "policy_snapshot": ("platform", "policy_id", "state"),
    "ai_usage": ("platform", "credential", "model"),
    "data_access": ("platform", "actor", "resource", "operation"),
}

# Allowed values for enumerated fields (v0.2).
ENUMS: dict[str, dict[str, frozenset[str]]] = {
    "entity_snapshot": {"entity_type": frozenset({
        "person", "account", "group", "role", "application", "service_principal",
        "ai_project", "service_account", "credential", "seat", "resource", "model", "tool",
        "policy"})},
    "grant": {"grant_type": frozenset({"delegated", "application"})},
    "ownership": {"relation": frozenset({"owner", "creator"})},
    "membership": {"relation": frozenset({"member", "role", "eligible", "project_member",
                                          "workspace_member"})},
    "policy_snapshot": {"state": frozenset({"enabled", "disabled", "report_only"})},
}
ENUMS["signin"] = {"risk_level": frozenset({"none", "low", "medium", "high", "hidden",
                                            "unknownFutureValue"})}

# Values "unknown" is allowed for, and expected: unknown is a value, never a blank.
UNKNOWN = "unknown"

OBJECT_FIELDS = ("args", "extra", "attrs", "include", "exclude")
LIST_FIELDS = ("scopes", "categories", "refs", "controls")
INT_FIELDS = ("requests", "tokens_in", "tokens_out")


def parse_ts(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp. Naive times are read as UTC. Returns None if invalid."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso_z(when: datetime) -> str:
    """UTC timestamp as `YYYY-MM-DDTHH:MM:SS[.ffffff]Z`, so string order is time order."""
    text = when.astimezone(timezone.utc).replace(tzinfo=None).isoformat()
    return text + "Z"


@dataclass(frozen=True)
class Tables:
    """The contract as used: the tables above plus every plug-in's fact types and values."""

    estate_types: frozenset[str]
    event_types: frozenset[str]
    by_version: dict[str, frozenset[str]]
    required_by_type: dict[str, tuple[str, ...]]
    enums: dict[str, dict[str, frozenset[str]]]
    one_of: dict[str, tuple[str, ...]]


_cache: tuple[Any, int, Tables] | None = None


def tables() -> Tables:
    """The contract tables with the active registry's additions (cached per revision)."""
    global _cache
    from soldado.plugins import active

    registry = active()
    if _cache is not None and _cache[0] is registry and _cache[1] == registry.revision:
        return _cache[2]
    required = dict(REQUIRED_BY_TYPE)
    enums = {k: dict(v) for k, v in ENUMS.items()}
    one_of = dict(ONE_OF_BY_TYPE)
    for spec in registry.event_types.values():
        required[spec.name] = spec.required
        enums[spec.name] = dict(spec.enums)
        if spec.one_of:
            one_of[spec.name] = spec.one_of
    for (etype, name), values in registry.enum_values.items():
        current = enums.setdefault(etype, {})
        current[name] = frozenset(current.get(name, frozenset()) | values)
    estate = V02_EVENT_TYPES | frozenset(registry.event_types)
    every = V01_EVENT_TYPES | estate
    result = Tables(estate, every, {"0.1": V01_EVENT_TYPES, "0.2": every}, required, enums,
                    one_of)
    _cache = (registry, registry.revision, result)
    return result


def _empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def validate(obj: Any) -> list[str]:
    """Return every reason this object breaks the contract (empty list = valid).

    Uniqueness of `event_id` across a file is checked by the raw layer.
    """
    if not isinstance(obj, dict):
        return ["line is not a JSON object"]
    reasons: list[str] = []
    version = obj.get("contract_version")
    etype = obj.get("type")
    known_version = isinstance(version, str) and version in SUPPORTED_CONTRACT_VERSIONS
    required = REQUIRED if etype in V01_EVENT_TYPES or not known_version else REQUIRED_COMMON
    if etype == "signin" and version == "0.2":
        required = REQUIRED_COMMON + ("actor",)  # a sign-in export has no AI session
    for name in required:
        if _empty(obj.get(name)):
            reasons.append(f"missing required field '{name}'")
    if not _empty(version) and not known_version:
        supported = ", ".join(sorted(SUPPORTED_CONTRACT_VERSIONS))
        reasons.append(f"unsupported contract_version {version!r} (supported: {supported})")
    if not _empty(etype):
        t = tables()
        allowed = t.by_version.get(version, t.event_types) if known_version \
            else t.event_types
        if etype not in t.event_types:
            reasons.append(f"unknown event type {etype!r}")
        elif etype not in allowed:
            reasons.append(f"event type {etype!r} needs contract_version 0.2 or later")
        else:
            for name in t.required_by_type[etype]:
                if _empty(obj.get(name)):
                    reasons.append(f"missing field '{name}' required for type '{etype}'")
            one_of = t.one_of.get(etype)
            if one_of and all(_empty(obj.get(name)) for name in one_of):
                reasons.append(f"type '{etype}' needs one of: {', '.join(one_of)}")
            for name, values in t.enums.get(etype, {}).items():
                value = obj.get(name)
                if not _empty(value) and value not in values:
                    reasons.append(f"field '{name}' is {value!r}, not one of "
                                   f"{', '.join(sorted(values))}")
    if not _empty(obj.get("ts")) and parse_ts(obj.get("ts")) is None:
        reasons.append(f"ts {obj.get('ts')!r} is not an ISO-8601 timestamp")
    for name in OBJECT_FIELDS:
        if name in obj and obj[name] is not None and not isinstance(obj[name], dict):
            reasons.append(f"field '{name}' must be an object")
    for name in LIST_FIELDS:
        if name in obj and obj[name] is not None and not isinstance(obj[name], list):
            reasons.append(f"field '{name}' must be a list")
    for name in INT_FIELDS:
        value = obj.get(name)
        if name in obj and (not isinstance(value, int) or isinstance(value, bool) or value < 0):
            reasons.append(f"field '{name}' must be a whole number >= 0")
    return reasons


def is_interaction(event_type: str | None) -> bool:
    """True for the v0.1 interaction types, the ones that belong to an AI session."""
    return event_type in V01_EVENT_TYPES
