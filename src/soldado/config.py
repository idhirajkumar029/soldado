"""Load and validate the YAML configuration (aliases, policy, slices).

The open package reads identities and agents (`aliases.yaml`), the policy lists
(`policy.yaml`) and `retention_days` (`slices.yaml`). Plug-ins add their own config sections:
each one's loader reads what it needs from the same folder, and its result is kept in
`Config.extensions[<section>]`. A setting a section provides can also be read as an
attribute of the config (`config.<name>`), so plug-in code can stay simple.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

TEMPLATES = Path(__file__).resolve().parent / "templates" / "config"
TIERS = ("standard", "elevated", "privileged")
POLICY_LEVELS = ("allowed", "grey", "blocked")
POLICY_GROUPS = ("platforms", "tools", "sources", "destinations")


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    identities: dict[str, dict[str, Any]] = field(default_factory=dict)
    agents: dict[str, dict[str, Any]] = field(default_factory=dict)
    trusted_domains: list[str] = field(default_factory=list)
    sensitive_resources: list[str] = field(default_factory=list)
    egress_tools: list[str] = field(default_factory=list)
    policy_lists: dict[str, dict[str, list[str]]] = field(default_factory=dict)
    # slices.yaml: `soldado prune` removes internal outputs older than this (None: keep all).
    retention_days: int | None = None
    # slices.yaml `content.preview`: keep a short masked preview of each text in internal
    # outputs. Off by default: content is kept as hash, length and pii/secret flags only.
    content_preview: bool = False
    # True only for demo data (`--demo` or SOLDADO_DEMO=1).
    demo: bool = False
    # Plug-in config sections: section name -> whatever its loader returned.
    extensions: dict[str, Any] = field(default_factory=dict)

    def __getattr__(self, name: str) -> Any:
        """A setting no field holds: look in the plug-in config sections, in load order."""
        if name.startswith("__") or name == "extensions":
            raise AttributeError(name)
        for section in object.__getattribute__(self, "__dict__").get("extensions", {}).values():
            if hasattr(section, name):
                return getattr(section, name)
        raise AttributeError(f"config has no setting {name!r} (no plug-in config section "
                             "provides it)")

    @classmethod
    def load(cls, config_dir: str | Path) -> Config:
        from soldado.plugins import active

        base = Path(config_dir)
        if not base.is_dir():
            raise ConfigError(f"config directory not found: {base}")
        aliases = read_yaml(base / "aliases.yaml")
        policy = read_yaml(base / "policy.yaml")
        slices = read_yaml(base / "slices.yaml")
        cfg = cls(
            identities=_lower_keys(aliases.get("identities") or {}),
            agents=dict(aliases.get("agents") or {}),
            trusted_domains=[d.lower() for d in policy.get("trusted_domains") or []],
            sensitive_resources=list(policy.get("sensitive_resources") or []),
            egress_tools=list(policy.get("egress_tools") or []),
            policy_lists={
                group: {level: list((policy.get(group) or {}).get(level) or [])
                        for level in POLICY_LEVELS}
                for group in POLICY_GROUPS
            },
            retention_days=positive_int(slices.get("retention_days"), "retention_days", None),
            content_preview=content_preview(slices),
        )
        cfg.check()
        for name, loader in active().config_sections.items():
            cfg.extensions[name] = loader(base, cfg)
        return cfg

    def check(self) -> None:
        for key, entry in self.identities.items():
            if not isinstance(entry, dict):
                raise ConfigError(f"identity {key!r} must be a mapping")
            tier = entry.get("tier", "standard")
            if tier not in TIERS:
                raise ConfigError(f"identity {key!r}: tier {tier!r} not one of {TIERS}")
            if not isinstance(entry.get("aliases", []), list):
                raise ConfigError(f"identity {key!r}: aliases must be a list")
        for key, entry in self.agents.items():
            if not isinstance(entry, dict):
                raise ConfigError(f"agent {key!r} must be a mapping")
            for name in ("aliases", "can_use"):
                if not isinstance(entry.get(name, []), list):
                    raise ConfigError(f"agent {key!r}: {name} must be a list")

    def known_tools(self) -> set[str]:
        names = set(self.egress_tools)
        for level in POLICY_LEVELS:
            names.update(self.policy_lists["tools"][level])
        for entry in self.agents.values():
            names.update(entry.get("can_use") or [])
        return names


def retention_days(config_dir: str | Path) -> int | None:
    """slices.yaml `retention_days`, for `soldado prune` (which needs nothing else)."""
    return positive_int(read_yaml(Path(config_dir) / "slices.yaml").get("retention_days"),
                        "retention_days", None)


def content_preview(slices: dict[str, Any]) -> bool:
    """slices.yaml `content: {preview: true|false}` (default false)."""
    content = slices.get("content")
    if content is None:
        return False
    if not isinstance(content, dict):
        raise ConfigError("slices.yaml `content` must be a mapping: `content: {preview: false}`")
    preview = content.get("preview", False)
    if not isinstance(preview, bool):
        raise ConfigError("slices.yaml `content.preview` must be true or false")
    return preview


def read_yaml(path: Path) -> dict[str, Any]:
    """A config file that must exist and hold a mapping."""
    if not path.exists():
        raise ConfigError(f"missing config file: {path}")
    with open(path, encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path} must contain a mapping")
    return data


def positive_int(value: Any, name: str, default: int | None) -> int | None:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ConfigError(f"slices.yaml `{name}` must be a whole number of at least 1")
    return value


def _lower_keys(mapping: dict[str, Any]) -> dict[str, Any]:
    return {str(k).strip().lower(): v for k, v in mapping.items()}
