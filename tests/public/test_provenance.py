from support import DEMO

from soldado.layers.raw import read_raw


def test_every_event_triple_points_to_a_raw_event(result):
    raw = {e.event_id: e for e in read_raw(DEMO).events}
    event_triples = [t for t in result.canonical.triples if t.prov.layer == "canonical"]
    assert event_triples
    for t in event_triples:
        assert t.event_id in raw, t
        assert t.prov.raw_hash == raw[t.event_id].raw_hash
        assert t.prov.source_system == raw[t.event_id].get("source_system")
        assert t.prov.derived_by.startswith("canonical.")
        assert t.ts and t.session


def test_triple_shape_matches_spec(result):
    t = [t for t in result.canonical.triples if t.p.value == "sent_to"][0].to_dict()
    assert set(t) == {"id", "s", "p", "o", "ts", "session", "attrs", "prov"}
    assert set(t["prov"]) == {"event_id", "source_system", "raw_hash", "layer", "derived_by"}
    assert t["prov"]["event_id"] == "evt-b7"
    assert t["ts"] == "2026-12-02T10:42:07Z"
