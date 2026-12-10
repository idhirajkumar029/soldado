"""Generated docs match the code; documented examples are valid."""

import json
import re
import subprocess
import sys

from support import ROOT

from soldado.contract import validate


def test_data_manifest_is_up_to_date():
    res = subprocess.run([sys.executable, str(ROOT / "tools" / "gen_data_manifest.py"),
                          "--check"], capture_output=True)
    assert res.returncode == 0, "run: python tools/gen_data_manifest.py"


def test_contract_doc_examples_are_valid():
    text = (ROOT / "docs" / "contract.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```json\n(.*?)```", text, re.S)
    chunks = [chunk for block in blocks for chunk in block.split("\n\n") if chunk.strip()]
    events = [json.loads(chunk) for chunk in chunks]
    assert len(events) >= 2
    for event in events:
        assert validate(event) == [], event


def test_every_documented_type_is_in_the_contract():
    from soldado.contract import EVENT_TYPES

    text = (ROOT / "docs" / "contract.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `([a-z_]+)` \|", text, re.M)) & EVENT_TYPES
    assert documented == set(EVENT_TYPES)
