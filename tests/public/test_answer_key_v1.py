"""Kestrel Fin pack v1 (`tests/fixtures/kestrel_v1`): what the open build must find.

The pack is fully synthetic (`kestrel-fin.example`). If a change breaks one of these known
findings, this test fails.
"""

from __future__ import annotations

from collections import Counter

import pytest
from support import FIXTURES

from soldado import Engine
from soldado.extract import RegexExtractor

PACK = FIXTURES / "kestrel_v1"
EVENTS = PACK / "soldado_input" / "events.jsonl"
CONFIG = PACK / "soldado_input" / "config"


@pytest.fixture(scope="module")
def kestrel():
    return Engine.from_config(CONFIG, extractor=RegexExtractor(), demo=True).build(EVENTS)


def test_all_events_valid_and_sessions_counted(kestrel):
    assert len(kestrel.raw.events) == 151 and not kestrel.rejects
    assert len(kestrel.sessions) == 25


def test_name_matching(kestrel):
    refs = kestrel.canonical.event_refs
    by_actor: dict[str, set[str]] = {}
    for ev in kestrel.raw.events:
        by_actor.setdefault(ev.get("actor"), set()).add(refs[ev.event_id]["identity"])
    # The events only spell Vikram as VRAO; the other two spellings in the answer key are
    # checked through the identity resolver directly.
    assert by_actor["VRAO"] == {"identity:vikram.r@kestrel-fin.example"}
    from soldado.canonicals import ResolveContext, build_resolvers

    resolver = build_resolvers(kestrel.config)["identity"]
    ctx = ResolveContext(kestrel.config, RegexExtractor())
    for spelling in ("vikram", "Vikram Rao", "VRAO"):
        assert resolver.resolve(spelling, ctx).key == "identity:vikram.r@kestrel-fin.example"
    agents = {refs[ev.event_id]["agent"] for ev in kestrel.raw.events
              if ev.get("agent") in ("Finance Copilot", "FinanceCopilot")
              or str(ev.get("agent", "")).startswith("app-")}
    assert agents == {"agent:finance-copilot"}
    tools = {t.o for t in kestrel.graph.triples() if t.p.value == "invoked"}
    assert {"tool:fetch_url", "tool:read_file", "tool:send_email"} <= tools
    assert not {"tool:fetch-url", "tool:read file", "tool:sendemail"} & tools


def test_sessions_per_agent_in_the_pack(kestrel):
    counts = Counter(s.agent for s in kestrel.sessions.values())
    assert counts["agent:sales-assistant"] == 6
