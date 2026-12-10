from __future__ import annotations

import json
from pathlib import Path

import pytest
from support import CONFIG, DEMO

from soldado import Engine
from soldado.canonicals import ResolveContext, build_resolvers
from soldado.config import Config
from soldado.extract import RegexExtractor


@pytest.fixture(scope="session")
def config() -> Config:
    return Config.load(CONFIG)


@pytest.fixture(scope="session")
def ctx(config) -> ResolveContext:
    return ResolveContext(config, RegexExtractor())


@pytest.fixture(scope="session")
def resolvers(config):
    return build_resolvers(config)


@pytest.fixture(scope="session")
def result():
    return Engine.from_config(CONFIG, extractor=RegexExtractor(), demo=True).build(DEMO)


@pytest.fixture(scope="session")
def out_dir(result, tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("out")
    result.write_all(out)
    return out


@pytest.fixture(scope="session")
def raw_texts() -> list[str]:
    texts = []
    for line in DEMO.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("content"):
            texts.append(event["content"])
    return texts
