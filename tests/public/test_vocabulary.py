import subprocess
import sys
from pathlib import Path

import pytest

from soldado.plugins import isolated
from soldado.vocabulary import (
    PREDICATES,
    Kind,
    Layer,
    VocabularyError,
    band,
    edge,
    legacy_alias,
    line_style,
    node_type,
)

ROOT = Path(__file__).resolve().parents[2]


def test_every_documented_predicate_is_defined():
    expected = """account_of member_of has_role eligible_for owns created_by granted
        consented_by authenticates_as excluded_from belongs_to_project has_credential
        assigned_seat calls_model invoked accessed sent received retrieved_from
        sent_to""".split()
    assert set(PREDICATES) == set(expected)


@pytest.mark.parametrize("predicate", ["granted", "has_role", "owns", "eligible_for",
                                       "excluded_from", "assigned_seat", "consented_by"])
def test_permission_role_and_ownership_edges_are_authority(predicate):
    attrs = edge(predicate, "asserted", "entra")
    assert attrs.layer is Layer.AUTHORITY
    with pytest.raises(VocabularyError, match="cannot be observed"):
        edge(predicate, "observed", "entra")


def test_layer_comes_from_the_predicate():
    assert edge("invoked", "observed", "demo").layer is Layer.ACTIVITY
    with pytest.raises(VocabularyError, match="cannot be asserted"):
        edge("accessed", "asserted", "m365")


def _example_predicates(registry):
    registry.add_predicate("example_link", "example", "activity", derived_only=True)


def test_derived_edges_need_clues_and_derived_only_predicates():
    with pytest.raises(VocabularyError, match="clues"):
        edge("owns", "derived", "example", confidence=0.6)
    with isolated(_example_predicates):
        with pytest.raises(VocabularyError, match="only ever derived"):
            edge("example_link", "observed", "example")
        attrs = edge("example_link", "derived", "example", confidence=0.66,
                     clues=[{"clue": "example", "weight": 0.5}])
        assert attrs.to_dict()["band"] == "probable"
        assert attrs.layer is Layer.ACTIVITY
    with pytest.raises(VocabularyError, match="unknown predicate"):
        edge("example_link", "derived", "example", confidence=0.66, clues=[{"clue": "x"}])


def test_confidence_and_validity_are_checked():
    with pytest.raises(VocabularyError, match="certain"):
        edge("owns", "asserted", "entra", confidence=0.5)
    with pytest.raises(VocabularyError, match="outside"):
        edge("owns", "derived", "example", confidence=1.5, clues=[{"clue": "x"}])
    with pytest.raises(VocabularyError, match="before"):
        edge("owns", "asserted", "entra", valid_from="2026-02-01T00:00:00Z",
             valid_to="2026-01-01T00:00:00Z")
    with pytest.raises(VocabularyError, match="unknown predicate"):
        edge("likes", "asserted", "entra")


def test_bands_follow_the_documented_ranges():
    assert [band(c) for c in (0.9, 0.8, 0.79, 0.5, 0.49, 0.2, 0.19)] == [
        "confirmed", "confirmed", "probable", "probable", "possible", "possible", "none"]
    assert band(0.0, Kind.ASSERTED) == "confirmed"
    assert [line_style(b) for b in ("confirmed", "probable", "possible", "none")] == [
        "solid", "dashed", "dotted", None]


def test_node_types_and_legacy_alias():
    assert node_type("app:entra:123") == "application"
    assert node_type("aiproject:openai:proj_1") == "ai_project"
    assert node_type("policy:entra:ca-1") == "policy"
    with isolated():
        assert node_type("ou:Finance") is None
    with isolated(lambda r: r.add_node_type("org_unit", "ou:<name>")):
        assert node_type("ou:Finance") == "org_unit"
    assert node_type("identity:raj@corp.example") == "identity"
    assert node_type("nonsense") is None
    assert legacy_alias("identity:raj.m@corp.example") == "person:raj.m@corp.example"
    assert legacy_alias("identity:unresolved:rmehta") == "account:unknown:rmehta"
    assert legacy_alias("platform:openai/gpt-4o") == "model:openai/gpt-4o"
    assert legacy_alias("tool:send_email") == "tool:send_email"


def test_vocabulary_doc_is_up_to_date():
    res = subprocess.run([sys.executable, str(ROOT / "tools" / "gen_vocabulary_doc.py"),
                          "--check"], capture_output=True)
    assert res.returncode == 0, "run: python tools/gen_vocabulary_doc.py"
