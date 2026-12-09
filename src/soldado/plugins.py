"""Plug-ins: extend Soldado through the `soldado.plugins` entry-point group.

A plug-in is a module (or object) with `register(registry)`. Declare it in its package:

    [project.entry-points."soldado.plugins"]
    example = "example_plugin"

Soldado loads every plug-in once, the first time a registry is needed, in entry-point name
order. Set `SOLDADO_PLUGINS=0` to load none. See docs/plugins.md for each hook.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

ENTRY_POINT_GROUP = "soldado.plugins"


class PluginError(RuntimeError):
    pass


@dataclass
class AdapterSpec:
    """A source adapter: its mapping file, its `soldado init` label, and whether a missing
    export folder is skipped (optional) or an error."""

    name: str
    mapping: Path
    label: str
    optional: bool = False


@dataclass
class EstateStep:
    """A step of the estate build: `fn(builder)` runs after the step called `after`, or before
    the step called `before`, or at the end. `builder` is a
    `soldado.estate_build.EstateBuilder`."""

    name: str
    fn: Callable[[Any], None]
    after: str | None = None
    before: str | None = None


@dataclass
class EventType:
    """A contract v0.2 fact type added by a plug-in: its required fields, the allowed values
    of any enumerated field, and fields of which at least one is required."""

    name: str
    required: tuple[str, ...] = ()
    enums: dict[str, frozenset[str]] = field(default_factory=dict)
    one_of: tuple[str, ...] = ()


@dataclass
class ViewDecorator:
    """Changes how `soldado view` draws nodes. `node(key, attrs)` returns None or a dict with
    any of `label` (replaces the label), `border` (a colour), `title` (extra hover lines),
    `hide` (attribute names left out of the hover text); `legend` is a line of HTML for the
    legend panel."""

    node: Callable[[str, dict[str, Any]], dict[str, Any] | None]
    legend: str = ""


@dataclass
class SummaryContributor:
    """Adds keys to `BuildResult.summary()` and lines to `soldado build`'s output.
    `lines(summary)` returns `(text, to_stderr)` pairs."""

    summary: Callable[[Any], dict[str, Any]]
    lines: Callable[[dict[str, Any]], list[tuple[str, bool]]] | None = None


@dataclass
class Registry:
    plugins: list[str] = field(default_factory=list)
    versions: dict[str, str] = field(default_factory=dict)  # plug-in name -> its package version
    adapters: dict[str, AdapterSpec] = field(default_factory=dict)
    transforms: dict[str, Callable[[Any], Any]] = field(default_factory=dict)
    templates: list[Path] = field(default_factory=list)
    config_sections: dict[str, Callable[[Path, Any], Any]] = field(default_factory=dict)
    checks: list[Callable[[Any], None]] = field(default_factory=list)
    estate_steps: list[EstateStep] = field(default_factory=list)
    rules: list[Callable[[Any], list[Any]]] = field(default_factory=list)
    finding_steps: list[Callable[[Any], list[Any]]] = field(default_factory=list)
    post_finding_steps: list[Callable[[Any], None]] = field(default_factory=list)
    writers: list[Callable[[Any, Path], list[Path]]] = field(default_factory=list)
    summary_contributors: list[SummaryContributor] = field(default_factory=list)
    commands: list[Any] = field(default_factory=list)
    event_types: dict[str, EventType] = field(default_factory=dict)
    enum_values: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    predicates: dict[str, Any] = field(default_factory=dict)  # name -> PredicateDef
    node_types: dict[str, str] = field(default_factory=dict)  # name -> key template
    output_loaders: list[Callable[[Path, Any], None]] = field(default_factory=list)
    view_decorators: list[ViewDecorator] = field(default_factory=list)
    # Bumped by every vocabulary or contract change, so cached tables know to rebuild.
    revision: int = 0

    # adapters ---------------------------------------------------------------------
    def add_adapter(self, name: str, mapping: str | Path, label: str, optional: bool = False,
                    transforms: dict[str, Callable[[Any], Any]] | None = None) -> None:
        """A source adapter (`mapping.yaml`) with the named transforms its mapping uses."""
        self.adapters[name] = AdapterSpec(name, Path(mapping), label, optional)
        for tname, fn in (transforms or {}).items():
            self.add_transform(tname, fn)

    def add_transform(self, name: str, fn: Callable[[Any], Any]) -> None:
        """A named value transform for mappings (`{from: field, as: <name>}`)."""
        self.transforms[name] = fn

    def add_templates(self, folder: str | Path) -> None:
        """A folder of starter config files for `soldado init`. A file in a later folder
        replaces the file at the same relative path in an earlier one."""
        self.templates.append(Path(folder))

    # config -----------------------------------------------------------------------
    def add_config_section(self, name: str, loader: Callable[[Path, Any], Any]) -> None:
        """`loader(config_dir, config)` runs at the end of `Config.load`; its result is kept
        in `config.extensions[name]` and its attributes read as `config.<attr>`."""
        self.config_sections[name] = loader

    def add_check(self, fn: Callable[[Any], None]) -> None:
        """`fn(config)` runs before each build does any work; raise to refuse the build."""
        self.checks.append(fn)

    # contract and vocabulary ---------------------------------------------------------
    def add_event_type(self, name: str, required: tuple[str, ...] = (),
                       enums: dict[str, set[str] | frozenset[str]] | None = None,
                       one_of: tuple[str, ...] = ()) -> None:
        """A contract v0.2 fact type for the plug-in's adapters (no session needed)."""
        from soldado.contract import EVENT_TYPES

        if name in EVENT_TYPES:
            raise PluginError(f"event type {name!r} is already part of the contract")
        self.event_types[name] = EventType(
            name, tuple(required), {k: frozenset(v) for k, v in (enums or {}).items()},
            tuple(one_of))
        self.revision += 1

    def add_enum_values(self, event_type: str, field_name: str, values: set[str] | list[str]
                        ) -> None:
        """More allowed values for an enumerated field of an existing event type, for example
        another `entity_type` of `entity_snapshot`."""
        self.enum_values.setdefault((event_type, field_name), set()).update(values)
        self.revision += 1

    def add_predicate(self, name: str, family: str, layer: str, derived_only: bool = False,
                      meaning: str = "") -> None:
        """A predicate for estate edges. `layer` is "authority" or "activity"."""
        from soldado.vocabulary import PREDICATES, Layer, PredicateDef

        if name in PREDICATES:
            raise PluginError(f"predicate {name!r} is already in the vocabulary")
        self.predicates[name] = PredicateDef(name, family, Layer(layer), derived_only, meaning)
        self.revision += 1

    def add_node_type(self, name: str, key_template: str) -> None:
        """A node type and its key template, for example `"ticket", "ticket:<platform>:<id>"`."""
        from soldado.vocabulary import NODE_KEYS

        if name in NODE_KEYS:
            raise PluginError(f"node type {name!r} is already in the vocabulary")
        self.node_types[name] = key_template
        self.revision += 1

    # build ------------------------------------------------------------------------
    def add_estate_step(self, name: str, fn: Callable[[Any], None],
                        after: str | None = None, before: str | None = None) -> None:
        """`fn(builder)` after the step named `after`, or before the one named `before`."""
        self.estate_steps.append(EstateStep(name, fn, after, before))

    def add_rule(self, fn: Callable[[Any], list[Any]]) -> None:
        """An activity rule `fn(RuleContext) -> list[Flag]`, run before the `@rule` registry."""
        self.rules.append(fn)

    def add_finding_step(self, fn: Callable[[Any], list[Any]]) -> None:
        """`fn(BuildContext) -> list[Flag | Signal]`, after the rules and the estate."""
        self.finding_steps.append(fn)

    def add_post_finding_step(self, fn: Callable[[Any], None]) -> None:
        """`fn(BuildContext)` after every finding step: may change or add findings."""
        self.post_finding_steps.append(fn)

    def add_writer(self, fn: Callable[[Any, Path], list[Path]]) -> None:
        """`fn(BuildResult, out_dir) -> written paths`, after the open outputs."""
        self.writers.append(fn)

    def add_output_loader(self, fn: Callable[[Path, Any], None]) -> None:
        """`fn(internal_dir, outputs)` when a finished build is read back from `out/`
        (`soldado.outputs.BuildOutputs.load`): read the plug-in's own files."""
        self.output_loaders.append(fn)

    def add_view_decorator(self, node: Callable[[str, dict[str, Any]], dict[str, Any] | None],
                           legend: str = "") -> None:
        """Change how `soldado view` draws nodes (see `ViewDecorator`)."""
        self.view_decorators.append(ViewDecorator(node, legend))

    def add_summary(self, summary: Callable[[Any], dict[str, Any]],
                    lines: Callable[[dict[str, Any]], list[tuple[str, bool]]] | None = None
                    ) -> None:
        self.summary_contributors.append(SummaryContributor(summary, lines))

    def add_command(self, command: Any) -> None:
        """A `click` command for the `soldado` CLI (replaces a placeholder of the same name)."""
        self.commands.append(command)

    # helpers ----------------------------------------------------------------------
    def template_files(self) -> dict[Path, Path]:
        """Relative path -> template file, later folders winning."""
        files: dict[Path, Path] = {}
        for folder in self.templates:
            for path in sorted(folder.rglob("*.yaml")):
                files[path.relative_to(folder)] = path
        return dict(sorted(files.items()))


def builtin(registry: Registry) -> None:
    """What the open package registers itself: the six open adapters and starter config."""
    from soldado.adapters import register_builtin

    register_builtin(registry)


def load_plugins(registry: Registry) -> None:
    for ep in sorted(entry_points(group=ENTRY_POINT_GROUP), key=lambda e: e.name):
        try:
            target = ep.load()
            register = getattr(target, "register", target)
            register(registry)
        except Exception as exc:
            raise PluginError(f"plug-in {ep.name!r} ({ep.value}) failed to load: {exc}") from exc
        registry.plugins.append(ep.name)
        dist = getattr(ep, "dist", None)
        registry.versions[ep.name] = dist.version if dist is not None else "unknown"


def new_registry(plugins: bool = True) -> Registry:
    registry = Registry()
    builtin(registry)
    if plugins and os.environ.get("SOLDADO_PLUGINS", "1") != "0":
        load_plugins(registry)
    return registry


_active: Registry | None = None


def active() -> Registry:
    """The registry in use: built (and plug-ins loaded) on first use."""
    global _active
    if _active is None:
        _active = new_registry()
    return _active


@contextmanager
def isolated(*register_fns: Callable[[Registry], None]) -> Iterator[Registry]:
    """Use a registry with the open package only (plus `register_fns`) inside the block.
    For tests: `with isolated(): ...` runs Soldado as if no plug-in were installed."""
    global _active
    saved = _active
    registry = new_registry(plugins=False)
    for fn in register_fns:
        fn(registry)
    _active = registry
    try:
        yield registry
    finally:
        _active = saved
