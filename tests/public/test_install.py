"""The quickstart on the mini pack, through the CLI: init --non-interactive -> ingest -> build ->
view -> prune. Uses only the open package (plug-ins off)."""

from __future__ import annotations

import json
import os
import time

import pytest
from click.testing import CliRunner
from support import ROOT

from soldado.cli import main
from soldado.plugins import isolated

MINI = ROOT / "examples" / "kestrel-fin-mini"
START = MINI / "sources.example.yaml"

pytestmark = pytest.mark.skipif(not START.is_file(), reason="mini pack not in this checkout")


def run(*args: str) -> str:
    res = CliRunner().invoke(main, list(args))
    assert res.exit_code == 0, f"soldado {' '.join(args)}\n{res.output}"
    return res.output


def test_quickstart_on_the_mini_pack(tmp_path):
    work, out = tmp_path / "work", tmp_path / "out"
    with isolated():
        run("init", str(tmp_path), "--from", str(START), "--non-interactive")
        config = tmp_path / "config"
        assert sorted(p.name for p in config.iterdir()) == \
            ["aliases.yaml", "policy.yaml", "slices.yaml"]
        run("ingest", str(tmp_path / "sources.yaml"), "--out", str(work))
        summary = json.loads((work / "ingest_summary.json").read_text(encoding="utf-8"))
        assert {s["source"] for s in summary["sources"]} == \
            {"entra", "okta", "openai", "anthropic", "github", "m365_copilot"}
        assert summary["rejected"] == 0
        run("build", str(work / "events.v02.jsonl"), "--config", str(config), "--out", str(out))
        for name in ("raw/events.valid.jsonl", "triples.jsonl", "graph.json", "graph.html",
                     "estate.json"):
            assert (out / "internal" / name).is_file(), name
        assert not (out / "share").exists()
        run("view", str(out))
        assert (out / "internal" / "view.html").is_file()

        # prune: an internal file older than retention_days goes, the rest stay
        old = out / "internal" / "graph.html"
        stamp = time.time() - 400 * 86400
        os.utime(old, (stamp, stamp))
        assert "would remove 1 file(s)" in run("prune", str(out), "--config", str(config),
                                                "--dry-run")
        assert old.exists()
        run("prune", str(out), "--config", str(config))
        assert not old.exists() and (out / "internal" / "estate.json").is_file()

        res = CliRunner().invoke(main, ["report", str(out)])
        assert res.exit_code == 1 and "needs Soldado Pro" in res.output
