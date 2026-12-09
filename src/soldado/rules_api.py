"""The rule interface: write your own rules over the activity graph.

A rule is a function `fn(ctx: RuleContext) -> list[Flag]`. Register it with `@rule("name")`
(it then runs in every build), or pass it to `Engine(rules=[fn])` for one engine only.
The open package ships no rules of its own; plug-ins add theirs through the plug-in registry.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from soldado.config import Config
from soldado.graph import SoldadoGraph
from soldado.layers.enrich import Session
from soldado.schema import Flag


@dataclass
class RuleContext:
    graph: SoldadoGraph
    sessions: dict[str, Session]
    config: Config

    def tier(self, session: Session) -> str:
        if session.identity and self.graph.has_node(session.identity):
            return self.graph.node(session.identity).get("tier", "standard")
        return "standard"

    def attr(self, key: str, name: str) -> object:
        return self.graph.node(key).get(name)


RuleFn = Callable[[RuleContext], list[Flag]]
# Rules registered with `@rule`: run by every engine, after the plug-ins' rules.
REGISTRY: dict[str, RuleFn] = {}


def rule(name: str) -> Callable[[RuleFn], RuleFn]:
    def wrap(fn: RuleFn) -> RuleFn:
        fn.rule_name = name  # type: ignore[attr-defined]
        REGISTRY[name] = fn
        return fn

    return wrap


def run_rules(ctx: RuleContext, rules: list[RuleFn] | None = None) -> list[Flag]:
    """Run `rules` (default: the `@rule` registry), then number the flags in session order."""
    selected = rules if rules is not None else list(REGISTRY.values())
    flags = [flag for fn in selected for flag in fn(ctx)]
    flags.sort(key=lambda f: (f.session, f.evidence[0].order if f.evidence else ("", 0)))
    for number, flag in enumerate(flags, start=1):
        flag.flag_id = f"flag-{number:03d}"
    return flags
