from support import CONFIG, DEMO

from soldado import Engine
from soldado.extract import RegexExtractor
from soldado.rules_api import REGISTRY, rule
from soldado.schema import Flag, Tier


def test_custom_rule_can_be_added():
    def any_prompt(ctx):
        return [Flag("", "any_prompt", Tier.NORMAL, s.session_id, s.identity, [], "a prompt", {})
                for s in ctx.sessions.values()]

    result = Engine.from_config(CONFIG, extractor=RegexExtractor(), rules=[any_prompt], demo=True) \
        .build(DEMO)
    assert sum(f.rule == "any_prompt" for f in result.flags) == 2
    assert "any_prompt" not in REGISTRY


def test_rule_decorator_registers():
    @rule("test_only_rule")
    def nothing(ctx):
        return []

    try:
        assert REGISTRY["test_only_rule"] is nothing
    finally:
        REGISTRY.pop("test_only_rule")


def test_tier_labels_and_no_old_severities(result):
    assert [t.label for t in Tier] == ["Urgent review needed", "Highlighted", "Normal"]
    for flag in result.flags:
        data = flag.to_dict()
        assert "severity" not in data
        assert data["tier"] in {t.value for t in Tier}
        assert data["tier_label"] == Tier(data["tier"]).label
