"""`soldado prune` and the SBOM script."""

from __future__ import annotations

import os
import time

import pytest
from click.testing import CliRunner
from support import ROOT

from soldado.cli import main


def test_prune_removes_only_old_internal_files(tmp_path):
    config = tmp_path / "config"
    config.mkdir()
    (config / "slices.yaml").write_text("retention_days: 30\nslices: {}\n")
    out = tmp_path / "out"
    old_file = out / "internal" / "raw" / "old.jsonl"
    new_file = out / "internal" / "flags.json"
    shared = out / "share" / "old.json"
    for p in (old_file, new_file, shared):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}")
    past = time.time() - 40 * 86400
    for p in (old_file, shared):
        os.utime(p, (past, past))
    runner = CliRunner()
    dry = runner.invoke(main, ["prune", str(out), "--config", str(config), "--dry-run"])
    assert dry.exit_code == 0 and "would remove 1 file(s)" in dry.output and old_file.exists()
    done = runner.invoke(main, ["prune", str(out), "--config", str(config)])
    assert done.exit_code == 0 and "removed 1 file(s) older than 30 days" in done.output
    assert not old_file.exists() and not old_file.parent.exists()
    assert new_file.exists() and shared.exists()  # recent files and share/ are kept
    (config / "slices.yaml").write_text("slices: {}\n")
    unset = runner.invoke(main, ["prune", str(out), "--config", str(config)])
    assert "retention_days is not set" in unset.output and new_file.exists()


def test_sbom_tool_is_dev_only():
    tomllib = pytest.importorskip("tomllib")  # Python 3.11+
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    assert not any("cyclonedx" in d for d in project["dependencies"])
    assert any(d.startswith("cyclonedx-bom") for d in project["optional-dependencies"]["dev"])
    script = (ROOT / "tools" / "sbom.sh").read_text()
    assert "requirements-lock.txt" in script and "cyclonedx" in script
    assert os.access(ROOT / "tools" / "sbom.sh", os.X_OK)
