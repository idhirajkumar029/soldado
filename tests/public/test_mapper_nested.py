"""Nested `each`, `^^` (the parent's parent) and `each_if` in the mapping engine."""

from __future__ import annotations

import json

from soldado.adapters.mapper import Mapping
from soldado.plugins import isolated

DOC = {"orgs": [
    {"name": "north", "teams": [
        {"label": "red", "people": [{"id": "p1", "ok": True}, {"id": "p2", "ok": False}]},
        {"label": "blue", "people": [{"id": "p3", "ok": True}]},
    ]},
    {"name": "south", "teams": []},
]}

SPEC = {
    "platform": "demo",
    "files": {"orgs.json": {"records": ".", "emit": [{
        "type": "entity_snapshot",
        "each": ["orgs", "teams", "people"],
        "each_optional": True,
        "id": ["^^name", "^label", "id"],
        "ts": None,
        "set": {"entity_type": "account"},
        "map": {"entity_id": "id", "attrs.team": "^label", "attrs.org": "^^name"},
    }]}},
}


def run(tmp_path, spec, doc=None):
    (tmp_path / "orgs.json").write_text(json.dumps([doc or DOC]))
    return Mapping(spec).run(tmp_path)


def test_each_goes_down_one_list_per_path_and_parents_reach_up(tmp_path):
    result = run(tmp_path, SPEC)
    assert not result.rejects
    got = {e["entity_id"]: (e["attrs"]["org"], e["attrs"]["team"]) for e in result.events}
    assert got == {"p1": ("north", "red"), "p2": ("north", "red"), "p3": ("north", "blue")}
    assert {e["event_id"] for e in result.events} == {
        "demo:orgs:north/red/p1", "demo:orgs:north/red/p2", "demo:orgs:north/blue/p3"}


def test_each_if_keeps_what_the_named_transform_accepts(tmp_path):
    spec = json.loads(json.dumps(SPEC))
    spec["files"]["orgs.json"]["emit"][0]["each_if"] = "only_ok"
    with isolated():
        from soldado.plugins import active

        active().add_transform("only_ok", lambda item: item.get("ok") is True)
        result = run(tmp_path, spec)
    assert sorted(e["entity_id"] for e in result.events) == ["p1", "p3"]


def test_a_missing_level_is_skipped_when_optional_and_rejected_when_not(tmp_path):
    optional = run(tmp_path, SPEC)
    assert not optional.rejects  # "south" has no teams to go down
    spec = json.loads(json.dumps(SPEC))
    del spec["files"]["orgs.json"]["emit"][0]["each_optional"]
    doc = {"orgs": [{"name": "east"}]}
    strict = run(tmp_path, spec, doc)
    assert [r.reason for r in strict.rejects] == ["'teams' is not a list"]


def test_a_single_path_and_one_caret_work_as_before(tmp_path):
    spec = {"platform": "demo", "files": {"orgs.json": {"records": "orgs", "emit": [{
        "type": "entity_snapshot", "each": "teams", "id": ["^name", "label"], "ts": None,
        "set": {"entity_type": "group"},
        "map": {"entity_id": "label", "attrs.org": "^name"}}]}}}
    (tmp_path / "orgs.json").write_text(json.dumps(DOC))  # a dict, read at `orgs`
    result = Mapping(spec).run(tmp_path)
    assert {(e["entity_id"], e["attrs"]["org"]) for e in result.events} == {
        ("red", "north"), ("blue", "north")}
