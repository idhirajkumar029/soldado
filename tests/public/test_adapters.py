"""The six open adapters: Entra, Okta, OpenAI, Anthropic, GitHub and Microsoft 365 Copilot
exports -> contract v0.2 events."""

from __future__ import annotations

import json

import pytest
from support import FIXTURES

from soldado.adapters import SourcesError, ingest, read_sources, run_adapter

V1_SOURCES = FIXTURES / "kestrel_v1" / "sources"


def test_unmappable_records_are_rejected_with_a_reason(tmp_path):
    folder = tmp_path / "entra"
    folder.mkdir()
    (folder / "users.json").write_text(json.dumps({"value": [
        {"id": "u1", "userPrincipalName": "a@x.example", "createdDateTime": "2026-01-01T00:00:00Z"},
        {"userPrincipalName": "no-id@x.example", "createdDateTime": "2026-01-01T00:00:00Z"},
        {"id": "u3", "userPrincipalName": "no-time@x.example"},
        "not an object"]}))
    (folder / "groups.json").write_text(json.dumps({"items": []}))
    result = run_adapter("entra", folder)
    reasons = sorted(r.reason for r in result.rejects)
    assert len(result.events) == 1
    assert any("no 'id'" in r for r in reasons)
    assert any("no time" in r for r in reasons)
    assert any("not an object" in r for r in reasons)
    assert any("documented shape" in r for r in reasons)  # groups.json has no `value`


def test_pack_v1_sources_load_partly_and_say_why():
    """Pack v1 was hand-made and differs from the documented shapes (docs/source-schemas.md):
    the adapters must not crash on it, and every reject must carry a reason."""
    entra = run_adapter("entra", V1_SOURCES / "entra")
    assert entra.events and entra.rejects
    assert all(r.reason for r in entra.rejects)
    openai = run_adapter("openai", V1_SOURCES / "openai")
    assert openai.events == [] and "usage_by_key.json" in openai.files_unknown
    github = run_adapter("github", V1_SOURCES / "github")
    assert any("documented shape" in r.reason for r in github.rejects)


def test_sources_file_errors(tmp_path):
    with pytest.raises(SourcesError, match="not found"):
        read_sources(tmp_path / "nope.yaml")
    bad = tmp_path / "sources.yaml"
    bad.write_text("sources:\n  salesforce: x\n")
    with pytest.raises(SourcesError, match="unknown source"):
        ingest(bad)
    bad.write_text("sources:\n  entra: missing-folder\n")
    with pytest.raises(SourcesError, match="not found"):
        ingest(bad)
    bad.write_text("sources:\n  entra: skip\nas_of: yesterday\n")
    with pytest.raises(SourcesError, match="as_of"):
        ingest(bad)


# --------------------------------------------------------------------------- slice 2




# What would carry prompt, response or message text, as a target key or a source field name.
CONTENT_NAMES = {"content", "contents", "prompt", "prompts", "response", "responses", "message",
                 "messages", "text", "body", "completion", "completions", "input", "output",
                 "transcript", "conversation"}


def _segments(name: str) -> set[str]:
    return {s.lower().lstrip("^$") for s in str(name).replace("*", "").split(".") if s}


def test_public_adapters_map_metadata_only():
    """No open adapter maps a prompt, response or message field into the events `ingest`
    writes: work/events.v02.jsonl gets metadata only from them."""
    import yaml

    from soldado.adapters import HERE, PUBLIC_ADAPTERS

    for name, _label in PUBLIC_ADAPTERS:
        spec = yaml.safe_load((HERE / name / "mapping.yaml").read_text(encoding="utf-8"))
        for fname, fspec in spec["files"].items():
            for emit in fspec["emit"]:
                targets = list(emit.get("map") or {}) + list(emit.get("set") or {})
                sources = []
                for value in (emit.get("map") or {}).values():
                    sources.append(value["from"] if isinstance(value, dict) else value)
                for key in targets:
                    assert not _segments(key) & CONTENT_NAMES, (name, fname, key)
                for field in sources:
                    assert not _segments(field) & CONTENT_NAMES, (name, fname, field)
