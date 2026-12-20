import json
from pathlib import Path

import generate_sample_event as gen

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"


def test_committed_sample_matches_the_generator():
    """If this fails, regenerate it: python3.12 scripts/generate_sample_event.py"""
    committed = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert committed == gen.generate_event(gen.DEFAULT_SEED).to_dict()
