import builtins
import sys

from click.testing import CliRunner
from support import BAD, DEMO

from soldado import __version__
from soldado.cli import main
from soldado.extract import RegexExtractor, default_extractor


def test_validate_exit_codes():
    runner = CliRunner()
    ok = runner.invoke(main, ["validate", str(DEMO)])
    assert ok.exit_code == 0 and "valid: 13" in ok.output
    bad = runner.invoke(main, ["validate", str(BAD)])
    assert bad.exit_code == 1 and "rejected: 3" in bad.output


def test_version():
    res = CliRunner().invoke(main, ["--version"])
    assert __version__ in res.output


def test_works_without_spacy(monkeypatch):
    real_import = builtins.__import__

    def no_spacy(name, *args, **kwargs):
        if name == "spacy" or name.startswith("spacy."):
            raise ImportError("spaCy is not installed")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "spacy", raising=False)
    monkeypatch.setattr(builtins, "__import__", no_spacy)
    assert isinstance(default_extractor(), RegexExtractor)


class _Dist:
    version = "1.2.3"


class _EntryPoint:
    name, value, dist = "example", "example_plugin", _Dist()

    def load(self):
        return lambda registry: None


def test_version_lists_loaded_plugins(monkeypatch):
    from soldado import plugins

    monkeypatch.setattr(plugins, "entry_points", lambda group: [_EntryPoint()])
    monkeypatch.delenv("SOLDADO_PLUGINS", raising=False)
    monkeypatch.setattr(plugins, "_active", None)  # rebuilt with the fake plug-in
    res = CliRunner().invoke(main, ["--version"])
    assert res.exit_code == 0
    assert res.output.splitlines() == [f"soldado, version {__version__}",
                                       "plug-in example, version 1.2.3"]


def test_version_says_no_plugins_when_they_are_off(monkeypatch):
    from soldado import plugins

    monkeypatch.setattr(plugins, "entry_points", lambda group: [_EntryPoint()])
    monkeypatch.setenv("SOLDADO_PLUGINS", "0")
    monkeypatch.setattr(plugins, "_active", None)
    res = CliRunner().invoke(main, ["--version"])
    assert res.exit_code == 0
    assert res.output.splitlines() == [f"soldado, version {__version__}", "no plug-ins"]
