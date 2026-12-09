from support import BAD, DEMO

from soldado.contract import parse_ts, validate
from soldado.layers.raw import raw_hash, read_raw
from soldado.plugins import isolated


def good(**overrides):
    event = {"contract_version": "0.1", "event_id": "e1", "ts": "2026-12-02T10:00:00Z",
             "session": "s1", "type": "signin", "actor": "x", "source_system": "demo"}
    event.update(overrides)
    return event


def test_demo_file_is_all_valid():
    layer = read_raw(DEMO)
    assert len(layer.events) == 13
    assert layer.rejects == []


def test_bad_file_gives_three_distinct_reasons():
    layer = read_raw(BAD)
    assert layer.events == []
    assert len(layer.rejects) == 3
    reasons = [r.reason for r in layer.rejects]
    assert len(set(reasons)) == 3
    assert "actor" in reasons[0]
    assert "ISO-8601" in reasons[1]
    assert "malformed JSON" in reasons[2]


def test_type_specific_fields_are_required():
    assert validate(good()) == []
    assert any("tool" in r for r in validate(good(type="tool_call", agent="a")))
    assert any("source" in r for r in validate(good(type="retrieval", agent="a", content="c")))
    assert any("unknown event type" in r for r in validate(good(type="email")))
    assert any("contract_version" in r for r in validate(good(contract_version="9")))
    assert any("args" in r for r in validate(good(type="tool_call", agent="a", tool="t",
                                                   args=["not", "an", "object"])))
    assert validate("a string") == ["line is not a JSON object"]


def test_duplicate_event_ids_are_rejected(tmp_path):
    import json

    path = tmp_path / "dup.jsonl"
    path.write_text(json.dumps(good()) + "\n" + json.dumps(good()) + "\n")
    layer = read_raw(path)
    assert len(layer.events) == 1
    assert "duplicate" in layer.rejects[0].reason


def test_timestamps():
    assert parse_ts("2026-12-02T10:00:00Z").isoformat() == "2026-12-02T10:00:00+00:00"
    assert parse_ts("2026-12-02T15:30:00+05:30").hour == 10
    assert parse_ts("noon") is None


def test_raw_hash_ignores_key_order():
    assert raw_hash({"a": 1, "b": 2}) == raw_hash({"b": 2, "a": 1})


def test_contract_versions_are_a_set(monkeypatch):
    from soldado import contract

    assert contract.SUPPORTED_CONTRACT_VERSIONS == {"0.1", "0.2"}
    assert validate(good(contract_version="0.2")) == []
    assert validate(good(contract_version="0.1")) == []
    reasons = validate(good(contract_version="0.3"))
    assert reasons == ["unsupported contract_version '0.3' (supported: 0.1, 0.2)"]
    assert any("contract_version" in r for r in validate(good(contract_version=0.1)))
    assert any("contract_version" in r for r in validate(good(contract_version=["0.1"])))
    # Adding a version later is one line.
    monkeypatch.setattr(contract, "SUPPORTED_CONTRACT_VERSIONS",
                        frozenset({"0.1", "0.2", "0.3"}))
    assert validate(good(contract_version="0.3")) == []


_ids = iter(range(1, 10_000))


def v02(**fields):
    event = {"contract_version": "0.2", "event_id": f"f{next(_ids)}",
             "ts": "2026-12-01T00:00:00Z",
             "source_system": "entra"}
    event.update(fields)
    return event


VALID_V02 = [
    v02(type="entity_snapshot", platform="entra", entity_type="application",
        entity_id="app-1", attrs={"displayName": "Notetaker"}),
    v02(type="grant", platform="entra", grantee="app:entra:app-1", grant_type="application",
        scopes=["Files.ReadWrite.All"]),
    v02(type="ownership", platform="openai", subject="aiproject:openai:proj_1",
        owner="unknown", relation="owner"),
    v02(type="membership", platform="entra", member="account:entra:u1",
        container="role:entra:Global Administrator", relation="eligible"),
    v02(type="policy_snapshot", platform="entra", policy_id="ca-1", state="report_only",
        include={"users": ["All"]}, exclude={"users": ["u1"]}, controls=["mfa"]),
    v02(type="signin", actor="vikram.r@kestrel-fin.example", client_app_id="app-1",
        ca_result="notApplied", mfa_method="none", risk_level="medium"),
    v02(type="ai_usage", platform="openai", credential="cred:openai:key_1",
        model="gpt-4o", requests=12, tokens_in=1000, tokens_out=200),
    v02(type="data_access", platform="m365", actor="app:entra:app-1",
        resource="resource:file:board.pptx", operation="FileAccessed", label="unknown"),
]


def test_every_v02_type_validates():
    from soldado.contract import V02_EVENT_TYPES

    assert {e["type"] for e in VALID_V02} >= V02_EVENT_TYPES - {"signin"}
    for event in VALID_V02:
        assert validate(event) == [], event["type"]


def test_v02_types_need_v02_and_their_fields():
    grant = VALID_V02[1]
    assert any("needs contract_version 0.2" in r
               for r in validate({**grant, "contract_version": "0.1",
                                  "session": "s", "actor": "a"}))
    assert any("'scopes'" in r for r in validate({**grant, "scopes": None}))
    assert any("must be a list" in r for r in validate({**grant, "scopes": "Mail.Read"}))
    assert any("grant_type" in r for r in validate({**grant, "grant_type": "maybe"}))
    assert any("whole number" in r for r in validate({**VALID_V02[6], "requests": -1}))
    assert any("'owner'" in r for r in validate({**VALID_V02[2], "owner": ""}))
    with isolated():  # the open contract, whatever plug-ins are installed
        assert any("relation" in r for r in validate({**VALID_V02[2], "relation": "approver"}))


def test_v01_events_still_need_session_and_actor():
    event = good(contract_version="0.2", type="prompt", agent="a", content="c")
    assert validate(event) == []
    assert any("'session'" in r for r in validate({**event, "session": None}))


def test_ai_usage_needs_requests_or_tokens():
    base = {"contract_version": "0.2", "event_id": "u1", "ts": "2026-12-01T00:00:00Z",
            "source_system": "anthropic", "type": "ai_usage", "platform": "anthropic",
            "credential": "apikey_1", "model": "claude-sonnet-5-5"}
    assert validate({**base, "tokens_in": 10}) == []
    assert any("needs one of" in r for r in validate(base))
