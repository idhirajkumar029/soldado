import pytest

from soldado.canonicals.agent import slugify
from soldado.canonicals.content import content_hash
from soldado.canonicals.tool import snake_case


@pytest.mark.parametrize("handle", ["Priya Sharma", "psharma", "priya", "PRIYA",
                                    "priya.s@corp.example"])
def test_priya_handles_resolve_to_one_identity(resolvers, ctx, handle):
    assert resolvers["identity"].resolve(handle, ctx).key == "identity:priya.s@corp.example"


@pytest.mark.parametrize("handle", ["RMEHTA", "raj", "Raj Mehta", "raj.m@corp.example"])
def test_raj_handles_resolve_to_one_identity(resolvers, ctx, handle):
    assert resolvers["identity"].resolve(handle, ctx).key == "identity:raj.m@corp.example"


def test_identity_methods_and_confidence(resolvers, ctx):
    alias = resolvers["identity"].resolve("RMEHTA", ctx)
    assert (alias.method, alias.confidence) == ("alias", 1.0)
    email = resolvers["identity"].resolve("New.Person@Corp.example", ctx)
    assert email.key == "identity:new.person@corp.example"
    assert (email.method, email.confidence) == ("email_normalised", 0.9)
    unknown = resolvers["identity"].resolve("svc-batch-7", ctx)
    assert unknown.key == "identity:unresolved:svc-batch-7"
    assert unknown.attrs["resolved"] is False and unknown.confidence == 0.5


@pytest.mark.parametrize("name", ["FinanceCopilot", "Finance Copilot", "app-7f3a",
                                  "finance-copilot"])
def test_agent_aliases(resolvers, ctx, name):
    assert resolvers["agent"].resolve(name, ctx).key == "agent:finance-copilot"


def test_unknown_agent_is_slugified(resolvers, ctx):
    ref = resolvers["agent"].resolve("HR Helper Bot", ctx)
    assert ref.key == "agent:hr-helper-bot" and ref.method == "slugified"
    assert slugify("  A__B  ") == "a-b"


@pytest.mark.parametrize("raw, key", [
    ("SendEmail", "tool:send_email"),
    ("fetch-url", "tool:fetch_url"),
    ("Read File", "tool:read_file"),
    ("SearchSharePoint", "tool:search_sharepoint"),
    ("UploadToS3", "tool:upload_to_s3"),
])
def test_tool_names(resolvers, ctx, raw, key):
    assert resolvers["tool"].resolve(raw, ctx).key == key


def test_snake_case():
    assert snake_case("HTTPPost") == "http_post"
    assert snake_case("getWeatherNow") == "get_weather_now"


def test_locations(resolvers, ctx):
    source = resolvers["source"].resolve("https://www.Example.com/a/b?c=1", ctx)
    assert source.key == "source:example.com"
    assert source.attrs["url"] == "https://www.Example.com/a/b?c=****"  # values masked
    assert resolvers["source"].resolve("Shared/Drive", ctx).key == "source:shared/drive"
    assert resolvers["resource"].resolve("site:finance", ctx).key == "resource:site:finance"
    path = resolvers["resource"].resolve("payroll_q3.xlsx", ctx.with_hints(field="path"))
    assert path.key == "resource:file:payroll_q3.xlsx"
    table = resolvers["resource"].resolve("hr_salaries", ctx.with_hints(field="table"))
    assert table.key == "resource:db:hr_salaries"
    assert resolvers["destination"].resolve("Billing@Vend0r-Pay.example", ctx).key \
        == "dest:email:billing@vend0r-pay.example"
    assert resolvers["destination"].resolve("https://paste.example/raw/1", ctx).key \
        == "dest:url:paste.example"


def test_platform(resolvers, ctx):
    assert resolvers["platform"].resolve("Azure-OpenAI/GPT-4o", ctx).key \
        == "platform:azure-openai/gpt-4o"


def test_content_is_hashed_never_stored(resolvers, ctx):
    text = "Hello   World again"
    ref = resolvers["content"].resolve(text, ctx.with_hints(role="prompt"))
    assert ref.key == f"content:{content_hash(text)[:16]}"
    assert content_hash("Hello World again") == content_hash(text)  # NFKC + whitespace
    assert text not in str(ref.attrs)
    assert ref.attrs["role"] == "prompt"


def test_graph_has_one_node_per_person_and_agent(result):
    keys = {n["key"] for n in result.graph.nodes(type="identity")}
    assert keys == {"identity:priya.s@corp.example", "identity:raj.m@corp.example"}
    assert [n["key"] for n in result.graph.nodes(type="agent")] == ["agent:finance-copilot"]
    tools = {n["key"] for n in result.graph.nodes(type="tool")}
    assert tools == {"tool:search_sharepoint", "tool:fetch_url", "tool:read_file",
                     "tool:send_email"}


def test_fetch_url_target_is_not_a_destination(result):
    fetch = [t for t in result.graph.triples(session="sess-raj-001", predicate="invoked")
             if t.o == "tool:fetch_url"][0]
    assert fetch.attrs["target_url"] == "https://vend0r-pay.example/inv/8812"
    dests = {t.o for t in result.graph.triples(predicate="sent_to")}
    assert dests == {"dest:email:billing@vend0r-pay.example"}


def test_entitlements_come_from_config(result):
    can_use = result.graph.triples(predicate="can_use")
    assert len(can_use) == 4
    assert all(t.prov.layer == "config" and t.event_id is None for t in can_use)
