# Writing a Soldado plug-in

A plug-in adds to Soldado without changing it: new source adapters, config sections, estate
build steps, rules, findings, output files, summary lines and CLI commands. Soldado finds
plug-ins through a Python entry-point group, so installing the plug-in's package is all a user
does.

This page builds a small plug-in, `example_plugin`, one hook at a time. Every hook below is
exercised by `tests/public/test_plugins.py`, which is the best reference for exact behaviour.

## The shape of a plug-in

A plug-in is a module (or any object) with a `register(registry)` function. Declare it in the
plug-in package's `pyproject.toml`:

```toml
[project]
name = "example-plugin"
dependencies = ["soldado>=0.5.0a1"]

[project.entry-points."soldado.plugins"]
example = "example_plugin"
```

```python
# example_plugin/__init__.py
from soldado.plugins import Registry


def register(registry: Registry) -> None:
    registry.add_rule(every_session)
    ...
```

Soldado builds one registry the first time it needs one. It registers its own six adapters
and starter config first, then calls each plug-in's `register` in entry-point name order.
`soldado.plugins.active()` returns that registry.

- Set `SOLDADO_PLUGINS=0` to run with no plug-ins.
- A plug-in that fails to import or register stops Soldado with a `PluginError` that names it.
  Soldado does not run half-configured.

## Where each hook runs

`soldado build` runs these stages in order. The hooks that join a stage are shown in brackets.

1. **Checks** (`add_check`): each check gets the loaded config and may raise to refuse the build.
2. **Raw → canonical → enrich → graph**: the open layers. Adapters and transforms
   (`add_adapter`, `add_transform`) have already run at `soldado ingest`.
3. **Estate** (`add_estate_step`): the open steps (`snapshots`, `memberships`, `ownerships`,
   `credentials`, `grants`, `policies`, `signins`, `usage`, `seats`), with plug-in steps put
   before or after the step they name.
4. **Rules** (`add_rule`, plus the `@rule` registry in `soldado.rules_api`): each rule returns
   flags.
5. **Finding steps** (`add_finding_step`): each returns flags and signals.
6. **Post-finding steps** (`add_post_finding_step`): each may change or add findings.
7. **Write** (`add_writer`): the open files under `out/internal/`, then each writer's files.
8. **Summary** (`add_summary`): extra keys in `BuildResult.summary()` and extra lines in the
   output of `soldado build`.

`soldado init` uses the adapter labels and the starter templates (`add_templates`). The CLI
gains plug-in commands (`add_command`). The contract and the vocabulary take the plug-in's fact
types, node types and predicates (`add_event_type`, `add_enum_values`, `add_node_type`,
`add_predicate`) as soon as it is registered. Reading a finished build back from `out/`
(`soldado view`, plug-in commands) runs the output loaders (`add_output_loader`); `soldado
view` asks the view decorators how to draw each node (`add_view_decorator`).

## Hooks

### Adapters and transforms

```python
registry.add_adapter(
    "example",                              # the key in sources.yaml
    HERE / "adapters/example/mapping.yaml",  # the mapping file
    "Example source (users.json export)",    # the label soldado init shows
    optional=False,                          # True: a missing export folder is skipped, not an error
    transforms={"shout": shout},             # named value transforms the mapping uses
)
registry.add_transform("shout", shout)       # or one at a time
```

A mapping turns export files into contract v0.2 events. Copy one from
`src/soldado/adapters/*/mapping.yaml`. A field can go through a transform:

```yaml
platform: example
files:
  users.json:
    records: users
    emit:
      - type: entity_snapshot
        id: [id]
        ts: {from: seen, as: iso}
        set: {entity_type: account}
        map:
          entity_id: id
          attrs.display_name: {from: name, as: shout}
```

A transform takes one value and returns the new value, or `None` to leave the field out.

For nested exports, `each` may list one path per level (`each: [resourceSpans, scopeSpans,
spans]`), `^name` reads the record one level up and `^^name` two levels up, and `each_if:
<transform>` keeps only the elements that named transform returns true for. The header of
`src/soldado/adapters/mapper.py` describes every mapping key.
Adapters are read-only. They read export files from disk and never call a network API.

### Starter config

```python
registry.add_templates(HERE / "templates")
```

`soldado init` copies every `*.yaml` under the folder into the user's `config/`. Folders
registered later win, so a plug-in file with the same relative path as an open starter file
(for example `policy.yaml`) replaces it. `init` never overwrites a file the user already has.

### Config sections

```python
class ExampleSettings:
    def __init__(self, config_dir, config):
        self.greeting = read_yaml(config_dir / "example.yaml").get("greeting", "hello")


registry.add_config_section("example", ExampleSettings)
```

The loader runs at the end of `Config.load`, after the open fields are read and checked. Its
result is kept in `config.extensions["example"]`. Its attributes can also be read straight
off the config (`config.greeting`), which is convenient in rules. Raise
`soldado.config.ConfigError` to report a bad file.

### Checks

```python
def require_greeting(config) -> None:
    if not config.greeting:
        raise ConfigError("example.yaml: greeting is required")


registry.add_check(require_greeting)
```

Checks run before a build reads any events.

### Fact types, node types and predicates

```python
registry.add_event_type("example_fact", required=("platform", "thing"),
                        enums={"level": {"low", "high"}})
registry.add_enum_values("entity_snapshot", "entity_type", {"widget"})
registry.add_node_type("widget", "widget:<platform>:<id>")
registry.add_predicate("example_of", "example", "authority")
registry.add_predicate("example_link", "example", "activity", derived_only=True)
```

- `add_event_type` adds a contract v0.2 fact type: no session, the fields it requires, and
  the allowed values of any enumerated field. A name the contract already has is refused.
- `add_enum_values` allows more values for an enumerated field of an existing type.
- `add_node_type` and `add_predicate` extend [the vocabulary](vocabulary.md). A predicate's
  layer is `authority` or `activity`; a `derived_only` predicate is never asserted or
  observed. Names the vocabulary already has are refused.

Without the plug-in, its events are rejected as unknown types and its predicates are unknown.

### Estate steps

```python
def mark_example(b) -> None:  # b: soldado.estate_build.EstateBuilder
    b.est.node("example:marker", type="example", name="marker")


registry.add_estate_step("mark_example", mark_example, after="snapshots")
```

A step gets the `EstateBuilder`:

- `b.est`: the estate graph.
- `b.by_type`: the events, by type.
- `b.config`: the config.
- `b.context`: the build so far.
- `b.extras`: a dict shared with later stages.
- `b.resolver`: decides which person an email belongs to. The open resolver links nobody.

`after` names an open step or an earlier plug-in step; `before="snapshots"` puts a step ahead
of one instead. Neither (or an unknown name) puts the step at the end. A step may take events
out of `b.by_type` before an open step reads them. Anything in `b.est.extra` is written to
`estate.json` as a top-level entry and read back by `Estate.read`.

### Rules

```python
from soldado.schema import Flag, Tier


def every_session(ctx) -> list[Flag]:  # ctx: soldado.rules_api.RuleContext
    return [Flag("", "example_rule", Tier.NORMAL, s.session_id, s.identity, [],
                 "a session", {}) for s in ctx.sessions.values()]


registry.add_rule(every_session)
```

`RuleContext` holds the activity graph, the sessions and the config. A rule can also register
itself with `@soldado.rules_api.rule("name")`. The open package ships no rules, so a build with
no plug-ins has no flags.

### Finding steps and post-finding steps

```python
from soldado.schema import Signal


def one_signal(build) -> list:  # build: soldado.engine.BuildContext
    return [Signal("EX-1", "example_signal", Tier.NORMAL, "example:subject", "Example",
                   "an example finding")]


def count_flags(build) -> None:
    build.extras["example_flags"] = len(build.flags)


registry.add_finding_step(one_signal)
registry.add_post_finding_step(count_flags)
```

A finding step returns new findings: each `Signal` goes to `build.signals`, anything else to
`build.flags`. A post-finding step runs after all of them and may change findings in place,
for example to raise a tier. `build.extras` reaches the `BuildResult` as `result.extras`.

### Writers

```python
def write_example(result, out) -> list:
    path = out / "internal" / "example.json"
    path.write_text(json.dumps({"sessions": len(result.sessions)}), encoding="utf-8")
    return [path]


registry.add_writer(write_example)
```

Writers run after the open files and return the paths they wrote. `soldado build` lists them.
Files with real identities belong in `out/internal/`. Anything in `out/share/` must be safe to
hand over.

### Reading a build back

```python
def load_example(internal, outputs) -> None:  # outputs: soldado.outputs.BuildOutputs
    path = internal / "example.json"
    if path.is_file():
        outputs.estate.extra["example"] = json.loads(path.read_text(encoding="utf-8"))


registry.add_output_loader(load_example)
```

`BuildOutputs.load(out)` reads `graph.json`, `estate.json` and `flags.json`, then calls each
loader with `out/internal/` so the plug-in can read its own files.

### The view

```python
def decorate(key: str, attrs: dict):
    if key.startswith("widget:"):
        return {"label": f"widget {attrs.get('name')}", "border": "#123456",
                "title": ["example: yes"], "hide": ["raw_payload"]}
    return None


registry.add_view_decorator(decorate, legend="Widgets have a dark blue ring")
```

For each node, `soldado view` merges what the decorators return: `label` replaces the label,
`border` sets the ring colour, `title` adds hover lines and `hide` leaves attributes out of the
hover text. `legend` is a line of HTML added to the legend panel.

### Summary

```python
registry.add_summary(
    lambda result: {"example_sessions": len(result.sessions)},
    lambda s: [(f"example: {s['example_sessions']} sessions", False)],  # (text, to_stderr)
)
```

The first function adds keys to `BuildResult.summary()`. The second (optional) returns lines
for the output of `soldado build`. When any plug-in adds summary lines, they replace the
default `estate: N nodes` line.

### Commands

```python
@click.command("hello")
def hello():
    click.echo("hello from example_plugin")


registry.add_command(hello)
```

Plug-in commands join the `soldado` group. The open CLI keeps a few command names
(`report`, `render`, `slice`) as placeholders that print a notice and exit 1. A plug-in
command with one of those names replaces the placeholder.

## Testing a plug-in

`soldado.plugins.isolated()` runs a block with the open package only, plus the register
functions you pass:

```python
from soldado.plugins import isolated


def test_example_rule():
    with isolated(example_plugin.register):
        result = Engine.from_config("config", demo=True).build("demo/events.jsonl")
    assert any(f.rule == "example_rule" for f in result.flags)
```

Load config inside the block too: `Config.load` reads config sections from the registry in use.
