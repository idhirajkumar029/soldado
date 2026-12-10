def attr(result, key, name):
    return result.graph.node(key)[name]


def test_trust_sensitivity_and_tiers(result):
    assert attr(result, "source:sharepoint.corp.example", "trust") == "trusted"
    assert attr(result, "source:vend0r-pay.example", "trust") == "untrusted"
    assert attr(result, "resource:file:payroll_q3.xlsx", "sensitivity") == "sensitive"
    assert attr(result, "resource:site:finance", "sensitivity") == "normal"
    assert attr(result, "dest:email:billing@vend0r-pay.example", "external") is True
    assert attr(result, "identity:raj.m@corp.example", "tier") == "privileged"
    assert attr(result, "identity:priya.s@corp.example", "tier") == "standard"


def test_policy_labels(result):
    assert attr(result, "tool:search_sharepoint", "policy") == "allowed"
    assert attr(result, "tool:fetch_url", "policy") == "grey"
    assert attr(result, "tool:send_email", "policy") == "grey"
    assert attr(result, "platform:azure-openai/gpt-4o", "policy") == "allowed"
    assert attr(result, "source:sharepoint.corp.example", "policy") == "allowed"
    assert attr(result, "source:vend0r-pay.example", "policy") == "grey"  # untrusted default


def test_blocked_wins(config):
    from soldado.layers.enrich import match_policy

    lists = {"allowed": ["*"], "grey": ["openai/*"], "blocked": ["openai/gpt-x"]}
    assert match_policy(["openai/gpt-x"], lists) == "blocked"
    assert match_policy(["openai/gpt-4o"], lists) == "grey"
    assert match_policy(["internal/llm"], lists) == "allowed"
    assert match_policy(["x"], {"allowed": [], "grey": [], "blocked": []}) is None


def test_sessions(result):
    priya, raj = result.sessions["sess-priya-001"], result.sessions["sess-raj-001"]
    assert priya.identity == "identity:priya.s@corp.example"
    assert priya.event_ids == [f"evt-a{i}" for i in range(1, 7)]
    assert priya.has_untrusted_content is False
    assert raj.agent == "agent:finance-copilot"
    assert raj.has_untrusted_content is True
    assert raj.untrusted_since == "2026-12-02T10:40:16Z"
    assert (raj.start, raj.end) == ("2026-12-02T10:40:00Z", "2026-12-02T10:42:07Z")


def test_session_subgraph(result):
    sub = result.graph.session("sess-priya-001")
    assert "identity:raj.m@corp.example" not in sub.g
    assert "source:sharepoint.corp.example" in sub.g


def test_paths_respect_time(result):
    paths = result.graph.paths_from("identity:raj.m@corp.example")
    assert paths
    for path in paths:
        assert all(a.order <= b.order for a, b in zip(path, path[1:], strict=False))
