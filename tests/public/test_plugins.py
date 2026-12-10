"""The plug-in boundary: a dummy plug-in (`example_plugin`, defined here) proves each hook."""

from __future__ import annotations

import json
from pathlib import Path

import click
import pytest
from click.testing import CliRunner
from support import CONFIG, DEMO

from soldado import Engine, plugins
from soldado.cli import PRO_ONLY, main
from soldado.config import Config
from soldado.estate_build import BASE_STEPS, compose
from soldado.extract import RegexExtractor
from soldado.plugins import EstateStep, PluginError, Registry, isolated
from soldado.schema import Flag, Signal, Tier

MAPPING = """\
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
"""


def shout(value):
    return None if value is None else str(value).upper()


def engine() -> Engine:
    return Engine.from_config(CONFIG, extractor=RegexExtractor(), demo=True)


# ------------------------------------------------------------------ adapters, init, templates
def test_adapter_with_transform_and_init_label(tmp_path):
    from soldado.adapters import ADAPTERS, ingest
    from soldado.initialise import LABELS

    mapping = tmp_path / "mapping.yaml"
    mapping.write_text(MAPPING, encoding="utf-8")
    exports = tmp_path / "exports"
    exports.mkdir()
    (exports / "users.json").write_text(json.dumps({"users": [
        {"id": "u1", "name": "sample user", "seen": "2026-01-05T10:00:00Z"}]}), encoding="utf-8")
    sources = tmp_path / "sources.yaml"
    sources.write_text("sources:\n  example: exports\n", encoding="utf-8")

    def register(r: Registry) -> None:
        r.add_adapter("example", mapping, "Example source (users.json)",
                      transforms={"shout": shout})

    assert "example" not in ADAPTERS
    with isolated(register):
        assert "example" in ADAPTERS
        assert LABELS["example"] == "Example source (users.json)"
        result = ingest(sources)
    assert "example" not in ADAPTERS  # the block's registry is gone
    assert [s["source"] for s in result.sources] == ["example"]
    (event,) = result.events
    assert event["platform"] == "example"
    assert event["attrs"]["display_name"] == "SAMPLE USER"


def test_optional_adapter_without_a_folder_is_skipped(tmp_path):
    from soldado.adapters import OPTIONAL, ingest

    mapping = tmp_path / "mapping.yaml"
    mapping.write_text(MAPPING, encoding="utf-8")
    sources = tmp_path / "sources.yaml"
    sources.write_text("sources:\n  example: missing\n", encoding="utf-8")

    with isolated(lambda r: r.add_adapter("example", mapping, "Example", optional=True,
                                          transforms={"shout": shout})):
        assert "example" in OPTIONAL
        result = ingest(sources)
    assert "example" in result.skipped


def test_templates_add_and_replace_starter_files(tmp_path):
    from soldado.initialise import write_config

    folder = tmp_path / "templates"
    folder.mkdir()
    (folder / "example.yaml").write_text("example: {}\n", encoding="utf-8")
    (folder / "policy.yaml").write_text("# replaced by the plug-in\n", encoding="utf-8")

    with isolated():
        plain = sorted(p.name for p in write_config(tmp_path / "a"))
    with isolated(lambda r: r.add_templates(folder)):
        written = sorted(p.name for p in write_config(tmp_path / "b"))
    assert "example.yaml" not in plain
    assert written == sorted(plain + ["example.yaml"])
    assert (tmp_path / "b" / "policy.yaml").read_text() == "# replaced by the plug-in\n"


# ------------------------------------------------------------------------------ config
def test_config_section_lands_in_extensions():
    class Settings:
        def __init__(self, base: Path, config) -> None:
            self.base = base
            self.greeting = "hello"
            self.retention = config.retention_days  # the open fields are loaded first

    with isolated(lambda r: r.add_config_section("example", Settings)):
        config = Config.load(CONFIG)
    assert isinstance(config.extensions["example"], Settings)
    assert config.greeting == "hello"  # section attributes read as config.<attr>
    assert config.retention == config.retention_days
    with pytest.raises(AttributeError):
        _ = config.no_such_setting


def test_check_can_refuse_a_build():
    def refuse(config) -> None:
        raise ValueError("refused by example_plugin")

    with isolated(lambda r: r.add_check(refuse)), pytest.raises(ValueError, match="refused"):
        engine().build(DEMO)


# ------------------------------------------------------------------------------- build
def test_estate_steps_run_after_their_anchor():
    seen: list[str] = []

    def after_snapshots(b) -> None:
        seen.append("after_snapshots")
        b.est.node("example:marker", type="example", name="marker")

    def at_the_end(b) -> None:
        seen.append("at_the_end")
        assert b.est.has("example:marker")

    steps = [EstateStep("at_the_end", at_the_end), EstateStep("after_snapshots",
                                                              after_snapshots, "snapshots")]
    names = [name for name, _ in compose(steps)]
    base = [name for name, _ in BASE_STEPS]
    assert names == [base[0], "after_snapshots", *base[1:], "at_the_end"]
    with isolated(lambda r: [r.add_estate_step(s.name, s.fn, s.after) for s in steps]):
        result = engine().build(DEMO)
    assert seen == ["after_snapshots", "at_the_end"]
    assert result.estate.has("example:marker")


def test_rules_finding_steps_and_post_finding_steps(tmp_path):
    def every_session(ctx) -> list[Flag]:
        return [Flag("", "example_rule", Tier.NORMAL, s.session_id, s.identity, [],
                     "a session", {}) for s in ctx.sessions.values()]

    def one_signal(build) -> list:
        return [Signal("EX-1", "example_signal", Tier.NORMAL, "example:subject", "Example",
                       "an example finding")]

    def mark(build) -> None:
        build.extras["example"] = len(build.flags)

    def register(r: Registry) -> None:
        r.add_rule(every_session)
        r.add_finding_step(one_signal)
        r.add_post_finding_step(mark)

    with isolated():
        plain = engine().build(DEMO)
    with isolated(register):
        result = engine().build(DEMO)
    assert plain.flags == [] and plain.signals == []  # the open package has no rules
    assert sum(f.rule == "example_rule" for f in result.flags) == len(result.sessions) == 2
    assert [s.rule for s in result.signals] == ["example_signal"]
    assert result.extras["example"] == 2


def test_estate_step_before_its_anchor():
    steps = [EstateStep("first", lambda b: None, before="snapshots"),
             EstateStep("after_usage", lambda b: None, after="usage")]
    names = [name for name, _ in compose(steps)]
    base = [name for name, _ in BASE_STEPS]
    assert names[:2] == ["first", base[0]]
    assert names[names.index("usage") + 1] == "after_usage"


def _example_contract(r: Registry) -> None:
    r.add_event_type("example_fact", required=("platform", "thing"),
                     enums={"level": {"low", "high"}})
    r.add_enum_values("entity_snapshot", "entity_type", {"widget"})
    r.add_predicate("example_of", "example", "authority")
    r.add_node_type("widget", "widget:<platform>:<id>")


def test_event_types_enum_values_predicates_and_node_types(tmp_path):
    from soldado.contract import validate
    from soldado.estate import Estate
    from soldado.vocabulary import node_type

    fact = {"contract_version": "0.2", "event_id": "x-1", "ts": "2026-12-01T00:00:00Z",
            "type": "example_fact", "source_system": "example", "platform": "example",
            "thing": "t1", "level": "high"}
    widget = {**fact, "event_id": "x-2", "type": "entity_snapshot", "entity_type": "widget",
              "entity_id": "w1"}
    assert any("unknown event type" in r for r in validate(fact))
    assert any("entity_type" in r for r in validate(widget))
    with isolated(_example_contract) as registry:
        assert validate(fact) == [] and validate(widget) == []
        assert any("'thing'" in r for r in validate({**fact, "thing": ""}))
        assert any("level" in r for r in validate({**fact, "level": "mid"}))
        assert any("needs contract_version 0.2" in r for r in validate(
            {**fact, "contract_version": "0.1", "session": "s", "actor": "a"}))
        assert node_type("widget:example:w1") == "widget"
        est = Estate()
        est.link("widget:example:w1", "example_of", "group:example:g1", "asserted", "example")
        est.extra["example_rows"] = [1, 2]
        est.write(tmp_path / "estate.json")
        back = Estate.read(tmp_path / "estate.json")
        assert back.extra == {"example_rows": [1, 2]}
        assert back.edges("example_of")[0]["layer"] == "authority"
        with pytest.raises(PluginError, match="already"):
            registry.add_predicate("owns", "example", "authority")
        with pytest.raises(PluginError, match="already"):
            registry.add_event_type("grant")
    assert validate(fact)  # the open contract again


def test_output_loader_and_view_decorator(tmp_path):
    from soldado.outputs import BuildOutputs
    from soldado.view import write_view

    loaded: list[str] = []

    def loader(internal: Path, outputs) -> None:
        loaded.append(internal.name)
        outputs.estate.extra["example_loaded"] = True

    def decorate(key: str, attrs: dict):
        if key.startswith("tool:"):
            return {"label": f"TOOL {key}", "border": "#123456", "title": ["example: yes"]}
        return None

    with isolated(lambda r: (r.add_output_loader(loader),
                             r.add_view_decorator(decorate, "Example legend line"))):
        engine().build(DEMO).write_all(tmp_path)
        outputs = BuildOutputs.load(tmp_path)
        page = write_view(outputs).read_text(encoding="utf-8")
    assert loaded == ["internal"] and outputs.estate.extra["example_loaded"]
    assert "Example legend line" in page and "#123456" in page and "example: yes" in page


def test_writer_and_summary(tmp_path):
    def writer(result, out: Path) -> list[Path]:
        path = out / "internal" / "example.json"
        path.write_text(json.dumps({"sessions": len(result.sessions)}), encoding="utf-8")
        return [path]

    def summary(result) -> dict:
        return {"example_sessions": len(result.sessions)}

    def register(r: Registry) -> None:
        r.add_writer(writer)
        r.add_summary(summary)

    with isolated(register):
        result = engine().build(DEMO)
        written = result.write_all(tmp_path)
        s = result.summary()
    assert tmp_path / "internal" / "example.json" in written
    assert s["example_sessions"] == 2
    assert {"events_read", "valid", "nodes", "estate_nodes"} <= set(s)


# --------------------------------------------------------------------------------- CLI
def test_summary_lines_in_build_output(tmp_path):
    def lines(s: dict) -> list[tuple[str, bool]]:
        return [(f"example: {s['example_sessions']} sessions", False)]

    args = ["build", str(DEMO), "--config", str(CONFIG), "--out", str(tmp_path), "--demo"]
    with isolated():
        plain = CliRunner().invoke(main, args)
    with isolated(lambda r: r.add_summary(lambda res: {"example_sessions": 2}, lines)):
        res = CliRunner().invoke(main, args)
    assert plain.exit_code == 0 and "estate: " in plain.output
    assert res.exit_code == 0, res.output
    assert "example: 2 sessions" in res.output
    assert "estate: " not in res.output  # a contributor replaces the default estate line


def test_commands_add_and_replace_placeholders():
    @click.command("hello")
    def hello() -> None:
        click.echo("hello from example_plugin")

    @click.command("report")
    def report() -> None:
        click.echo("example report")

    runner = CliRunner()
    with isolated():
        assert runner.invoke(main, ["hello"]).exit_code != 0
        for name in ("report", "render", "slice"):
            res = runner.invoke(main, [name, "--anything"])
            assert res.exit_code == 1 and res.output.strip() == PRO_ONLY
    with isolated(lambda r: [r.add_command(hello), r.add_command(report)]):
        assert runner.invoke(main, ["hello"]).output.strip() == "hello from example_plugin"
        assert runner.invoke(main, ["report"]).output.strip() == "example report"
        assert runner.invoke(main, ["render"]).output.strip() == PRO_ONLY
        assert "hello" in runner.invoke(main, ["--help"]).output


# ------------------------------------------------------------------------ entry points
class FakeEntryPoint:
    def __init__(self, name: str, target) -> None:
        self.name, self.value, self._target = name, f"{name}_plugin", target

    def load(self):
        if isinstance(self._target, Exception):
            raise self._target
        return self._target


def test_entry_points_load_in_name_order(monkeypatch):
    order: list[str] = []

    class ExamplePlugin:  # a module-like object with register()
        @staticmethod
        def register(r: Registry) -> None:
            order.append("example")

    eps = [FakeEntryPoint("zeta", lambda r: order.append("zeta")),
           FakeEntryPoint("example", ExamplePlugin)]
    monkeypatch.setattr(plugins, "entry_points", lambda group: eps)
    monkeypatch.delenv("SOLDADO_PLUGINS", raising=False)
    registry = plugins.new_registry()
    assert order == ["example", "zeta"]
    assert registry.plugins == ["example", "zeta"]
    assert set(registry.adapters) == {"entra", "okta", "openai", "anthropic", "github",
                                      "m365_copilot"}

    order.clear()
    monkeypatch.setenv("SOLDADO_PLUGINS", "0")
    assert plugins.new_registry().plugins == [] and order == []


def test_a_broken_plugin_names_itself(monkeypatch):
    eps = [FakeEntryPoint("broken", ImportError("no module named broken_plugin"))]
    monkeypatch.setattr(plugins, "entry_points", lambda group: eps)
    monkeypatch.delenv("SOLDADO_PLUGINS", raising=False)
    with pytest.raises(PluginError, match="'broken'"):
        plugins.new_registry()
