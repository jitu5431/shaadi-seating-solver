import json
from pathlib import Path

from shaadi.cli import main

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "sample_event.json"


def test_solve_prints_the_comparison_with_the_greedy_baseline(capsys):
    code = main(["solve", str(SAMPLE), "--seed", "1", "--seconds", "10", "--iterations", "20000", "--benchmark", "104"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Greedy only" in out and "Greedy + annealing" in out
    for label in ("Hard violations", "Elders at warm tables", "Apart rules kept (uncles apart)", "Iterations"):
        assert label in out
    assert "Benchmark 104: gap" in out
    assert "Elders' families need 69 seats" in out  # the deliberate warm-seat shortage is shown


def test_solve_reports_an_infeasible_event_and_exits_non_zero(tmp_path, capsys):
    event = {
        "guests": [{"id": f"G{i}", "name": f"Guest {i}", "party_id": "P1", "age": 30} for i in range(3)],
        "tables": [{"id": "T1", "capacity": 2}],
        "rules": [],
    }
    path = tmp_path / "too_small.json"
    path.write_text(json.dumps(event))
    assert main(["solve", str(path), "--seconds", "1"]) == 1
    out = capsys.readouterr().out
    assert "The event cannot be seated:" in out
    assert "Not enough seats" in out
