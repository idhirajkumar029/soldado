"""Content and URLs: what a build keeps of prompt text and of URLs."""

from __future__ import annotations

import json
import shutil
from urllib.parse import parse_qsl, urlsplit

import pytest
from support import CONFIG, DEMO, FIXTURES

from soldado import Engine
from soldado.canonicals.content import content_hash
from soldado.canonicals.location import mask_url, mask_value
from soldado.config import Config, ConfigError
from soldado.extract import RegexExtractor
from soldado.outputs import BuildOutputs
from soldado.view import write_view

REALISTIC = FIXTURES / "realistic_events.jsonl"
PLANTED_REJECT = "Planted rejected prompt: the merger codename is Bluefin"


def events(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def planted_token() -> str:
    """The fake token planted in the realistic fixture's fetch_url query string."""
    for event in events(REALISTIC):
        url = (event.get("args") or {}).get("url")
        if url:
            token = dict(parse_qsl(urlsplit(url).query)).get("token")
            if token:
                return token
    raise AssertionError("realistic fixture has no URL token")


def build_all(tmp_path, config_dir=CONFIG):
    """Demo + realistic events + two rejected lines that hold text, built and viewed."""
    lines = (DEMO.read_text(encoding="utf-8").splitlines()
             + REALISTIC.read_text(encoding="utf-8").splitlines())
    lines.append(json.dumps({"event_id": "bad-1", "type": "prompt", "content": PLANTED_REJECT}))
    lines.append('{"event_id": "bad-2", "content": "' + PLANTED_REJECT + '"')  # malformed
    source = tmp_path / "events.jsonl"
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    result = Engine.from_config(config_dir, extractor=RegexExtractor(), demo=True).build(source)
    result.write_all(out)
    write_view(BuildOutputs.load(out))
    return result, out, lines


def texts_under(out):
    for path in sorted(out.rglob("*")):
        if path.is_file():
            yield path, path.read_text(encoding="utf-8")


# ----------------------------------------------------------------------------- B.1 URLs
@pytest.mark.parametrize(("url", "masked"), [
    ("https://api.example/v1?token=abcdefghij1234&user=sample", "https://api.example/v1?token=****1234&user=****"),
    ("https://u:secret@host.example/a?k=x#f", "https://u:****@host.example/a?k=****#f"),
    ("https://a.example/cb#access_token=abcdefghijk&state=1", "https://a.example/cb#access_token=****hijk&state=****"),
    ("https://a.example/page#section-2", "https://a.example/page#section-2"),
    ("https://a.example/plain/path", "https://a.example/plain/path"),
    ("https://a.example/p?flag&empty=", "https://a.example/p?flag&empty="),
    ("https://[broken/x?y=1", "https://[broken/x"),
])
def test_mask_url_keeps_key_names_and_last_four(url, masked):
    assert mask_url(url) == masked


def test_short_values_are_masked_whole():
    assert mask_value("abcdefghi") == "****fghi"
    assert mask_value("abcdefgh") == "****"
    assert mask_value("") == ""


def test_planted_url_token_is_masked_everywhere(tmp_path):
    token = planted_token()
    result, out, _ = build_all(tmp_path)
    for path, body in texts_under(out):
        assert token not in body, path
    urls = [t.attrs["target_url"] for t in result.canonical.triples if "target_url" in t.attrs]
    assert any(f"token=****{token[-4:]}" in u for u in urls), urls
    for node in result.graph.g.nodes.values():
        assert token not in json.dumps(node, default=str)


# --------------------------------------------------------------------------- B.2 content
def test_no_planted_content_anywhere_under_out(tmp_path):
    _, out, lines = build_all(tmp_path)
    planted = [e["content"] for e in map(json.loads, lines[:-1])
               if isinstance(e.get("content"), str) and len(e["content"]) >= 12]  # not "hi"
    assert PLANTED_REJECT in planted and len(planted) >= 6
    for path, body in texts_under(out):
        for text in planted:
            assert text not in body, path
        assert "masked_preview" not in body, path


def test_raw_copy_keeps_hash_and_flags_in_place_of_text(tmp_path):
    result, out, _ = build_all(tmp_path)
    stored = events(out / "internal" / "raw" / "events.valid.jsonl")
    original = {e.event_id: e.data for e in result.raw.events}
    assert [e["event_id"] for e in stored] == list(original)
    with_content = [e for e in stored if "content" in e]
    assert with_content
    for event in with_content:
        text = original[event["event_id"]]["content"]
        assert set(event["content"]) == {"redacted", "sha256", "length", "pii", "secret"}
        assert event["content"]["sha256"] == content_hash(text)
        assert event["content"]["length"] == len(text)
        assert list(event) == list(original[event["event_id"]])  # same fields, same order
    # Every triple still points at the event as received, by its hash.
    hashes = {e.raw_hash for e in result.raw.events}
    cited = [t.prov.raw_hash for t in result.canonical.triples if t.prov.event_id]
    assert cited and all(h in hashes for h in cited)
    rejects = events(out / "internal" / "raw" / "rejects.jsonl")
    assert len(rejects) == 2
    assert all(set(r) == {"line", "reason", "sha256", "length"} for r in rejects)


def test_preview_is_opt_in(tmp_path):
    config = tmp_path / "config"
    shutil.copytree(CONFIG, config)
    with open(config / "slices.yaml", "a", encoding="utf-8") as handle:
        handle.write("\ncontent:\n  preview: true\n")
    assert Config.load(config).content_preview is True
    assert Config.load(CONFIG).content_preview is False
    result, out, _ = build_all(tmp_path, config)
    previews = [a["masked_preview"] for _, a in result.graph.g.nodes(data=True)
                if a.get("type") == "content"]
    assert previews and all(isinstance(p, str) for p in previews)
    assert "masked_preview" in (out / "internal" / "graph.json").read_text(encoding="utf-8")
    # The raw copy never keeps text, preview or not.
    stored = (out / "internal" / "raw" / "events.valid.jsonl").read_text(encoding="utf-8")
    assert PLANTED_REJECT not in stored and '"redacted": true' in stored


@pytest.mark.parametrize("bad", ["content: yes-please", "content:\n  preview: 1"])
def test_content_preview_must_be_a_boolean(tmp_path, bad):
    config = tmp_path / "config"
    shutil.copytree(CONFIG, config)
    with open(config / "slices.yaml", "a", encoding="utf-8") as handle:
        handle.write("\n" + bad + "\n")
    with pytest.raises(ConfigError, match="content"):
        Config.load(config)
