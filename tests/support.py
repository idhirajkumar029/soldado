"""Paths shared by the tests: `from support import CONFIG, DEMO`."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "demo" / "config"
DEMO = ROOT / "demo" / "events.jsonl"
BAD = ROOT / "demo" / "bad_events.jsonl"
FIXTURES = ROOT / "tests" / "fixtures"
