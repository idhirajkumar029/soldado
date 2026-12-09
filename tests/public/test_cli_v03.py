"""The quickstart through the real CLI: ingest -> build -> view."""

from __future__ import annotations

from click.testing import CliRunner

from soldado.cli import main


def test_ingest_reports_a_bad_sources_file(tmp_path):
    bad = tmp_path / "sources.yaml"
    bad.write_text("sources:\n  nope: x\n")
    result = CliRunner().invoke(main, ["ingest", str(bad), "--out", str(tmp_path / "o")])
    assert result.exit_code != 0 and "unknown source" in result.output
