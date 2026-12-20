import hashlib
import json
from pathlib import Path

import generate_sample_event as gen
from shaadi.models import load_event
from shaadi.validation import check_feasibility

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"

# Fingerprint of the sample's guests and rules. The Step 3 quality benchmark
# (total soft penalty 104) was computed on exactly this data: if this test
# fails, the guests changed and the benchmark no longer applies.
SAMPLE_GUESTS_AND_RULES_SHA256 = "5c44e4759d3500d55dcb7b8e024183bc7ff89fe1cb025b6b9181f58848abab73"


def test_committed_sample_matches_the_generator():
    """If this fails, regenerate it: python3.12 scripts/generate_sample_event.py"""
    committed = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert committed == gen.generate_event(gen.DEFAULT_SEED).to_dict()


def test_sample_guests_and_rules_are_unchanged():
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    canonical = json.dumps({"guests": data["guests"], "rules": data["rules"]}, sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(canonical.encode()).hexdigest() == SAMPLE_GUESTS_AND_RULES_SHA256


def test_sample_keeps_the_deliberate_warm_seat_scarcity():
    report = check_feasibility(load_event(SAMPLE))
    assert report.ok, report.errors
    assert any("Elders' families need 69 seats" in w and "which hold 60 seats" in w for w in report.warnings)
