import json
import re
from pathlib import Path

from shaadi.cli import main
from shaadi.evaluate import verify_plan
from shaadi.solver import load_plan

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


def _plan_file(tmp_path, capsys, iterations="20000"):
    path = tmp_path / "plan.json"
    assert main(["solve", str(SAMPLE), "--seed", "1", "--iterations", iterations, "--out", str(path)]) == 0
    assert f"Saved the plan to {path}." in capsys.readouterr().out
    return path


def test_rsvp_seats_a_late_family_from_a_plan_file(tmp_path, capsys):
    plan_file = _plan_file(tmp_path, capsys)
    updated = tmp_path / "updated.json"
    args = ["rsvp", str(plan_file), "--party", "Sharma family", "--size", "5", "--iterations", "20000"]
    assert main([*args, "--out", str(updated)]) == 0
    out = capsys.readouterr().out
    assert "Party:  Sharma family: 5 guests (G401-G405, party P111)" in out
    seated_by = re.search(r"Seated by keeping the party together \((1 table|2 close tables)\): (\d+) already-seated", out)
    assert seated_by and int(seated_by.group(2)) <= 6
    assert "Sharma family #5" in out and "Moved:" in out
    assert "Before" in out and "After" in out and "405/405" in out
    event, plan = load_plan(updated)
    assert len(event.guests) == 405
    assert verify_plan(event, plan.assignments) == []


def test_rsvp_explains_when_a_family_cannot_fit_and_keeps_the_plan(tmp_path, capsys):
    plan_file = _plan_file(tmp_path, capsys, iterations="0")
    before = plan_file.read_bytes()
    code = main(["rsvp", str(plan_file), "--party", "Huge family", "--size", "60", "--out", str(plan_file)])
    out = capsys.readouterr().out
    assert code == 1
    assert "Could not seat Huge family; the previous plan is unchanged:" in out
    assert "Not enough seats" in out
    assert plan_file.read_bytes() == before


def test_rsvp_reports_bad_input_without_a_traceback(tmp_path, capsys):
    plan_file = _plan_file(tmp_path, capsys, iterations="0")
    assert main(["rsvp", str(plan_file), "--party", "Sharma family", "--size", "3", "--ages", "40"]) == 2
    assert "Error: Give one age per guest" in capsys.readouterr().err
