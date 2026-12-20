"""One test for each backend bug found so far, so that none comes back. Each docstring says
what went wrong. The web UI's are in frontend/ (the list is in docs/testing.md)."""

import importlib
import json
import os
import re
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from shaadi.cli import main
from shaadi.evaluate import verify_plan
from shaadi.models import Event, Guest, Table, load_event
from shaadi.repair import repair
from shaadi.solver import Plan, load_plan, solve
from shaadi.validation import check_feasibility

BACKEND = Path(__file__).resolve().parents[1]
SAMPLE = BACKEND.parent / "data" / "sample_event.json"


def _template() -> dict:
    class Loader(yaml.SafeLoader):
        pass

    def any_tag(loader, suffix, node):  # !Ref X -> "X", and the like
        if isinstance(node, yaml.ScalarNode):
            return loader.construct_scalar(node)
        if isinstance(node, yaml.SequenceNode):
            return loader.construct_sequence(node)
        return loader.construct_mapping(node)

    Loader.add_multi_constructor("!", any_tag)
    return yaml.load((BACKEND / "template.yaml").read_text(), Loader=Loader)


@contextmanager
def _script(name: str) -> Iterator[ModuleType]:
    """Import one of the scripts in ../scripts, then put back the environment variables it sets
    when imported (dummy credentials and a local endpoint)."""
    saved = dict(os.environ)
    sys.modules.pop(name, None)
    try:
        yield importlib.import_module(name)
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_messages_use_the_singular_for_one():
    """Messages said "the 1 tables" and "1 seat-equivalents"."""
    event = Event(guests=[Guest("G1", "Guest 1", "P1", 80, uses_wheelchair=True)], tables=[Table("T1", 2, "warm", True)])
    report = check_feasibility(event)
    text = " ".join(report.errors + report.warnings + report.info)
    assert "for 1 guest, 1 wheelchair user counting as 2" in text and "(1 table)" in text and "(1 user x 2)" in text
    assert not re.search(r"\b1 (guests|tables|seats|users|elders|wheelchair users|seat-equivalents)\b", text), text
    short = check_feasibility(Event(guests=[Guest(f"G{i}", f"Guest {i}", "P1", 30) for i in range(11)], tables=[Table("T1", 10)]))
    assert short.errors[0].endswith("Add at least 1 seat.")


def test_the_cli_reports_how_many_tables_the_plan_uses(tmp_path, capsys):
    """The "Tables used" row of `solve` printed nonsense."""
    event = Event(guests=[Guest(f"G{i}", f"Guest {i}", "P1", 30) for i in range(4)], tables=[Table(f"T{i}", 10, x=float(i)) for i in range(3)])
    event_file, plan_file = tmp_path / "event.json", tmp_path / "plan.json"
    event_file.write_text(json.dumps(event.to_dict()))
    assert main(["solve", str(event_file), "--seed", "1", "--seconds", "5", "--iterations", "2000", "--out", str(plan_file)]) == 0
    row = re.search(r"^Tables used\s+(\d+)\s+(\d+)\s*$", capsys.readouterr().out, re.M)
    _, plan = load_plan(plan_file)
    assert row is not None
    assert int(row.group(1)) == int(row.group(2)) == len(set(plan.assignments.values())) == 1  # the family of 4 at one table


def _no_common_table() -> Event:
    """The elder may not sit in the draught, and the wheelchair user needs the only accessible
    table, which is draughty: no table suits both members of party PX."""
    return Event(
        guests=[Guest("E", "Elder", "PX", 80), Guest("W", "Wheelchair user", "PX", 40, uses_wheelchair=True)],
        tables=[Table("AD", 4, "draughty", True), Table("N1", 4, x=5.0)],
    )


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_party_that_no_one_table_suits_is_split_instead_of_crashing_the_solver(seed):
    """A party with no table that suits every member could crash the solver."""
    event = _no_common_table()
    plan = solve(event, seed=seed, time_budget_s=5, iterations=5_000)
    assert plan.solved and verify_plan(event, plan.assignments) == []
    assert plan.assignments == {"E": "N1", "W": "AD"}


def test_a_late_party_that_no_one_table_suits_is_seated_too():
    event = Event(guests=[Guest("G1", "Seated guest", "P1", 30)], tables=_no_common_table().tables)
    plan = Plan(status="solved", assignments={"G1": "N1"})
    result = repair(plan, event, _no_common_table().guests, seed=0, iterations=5_000)
    assert result.repaired, result.reasons
    assert verify_plan(result.event, result.plan.assignments) == []
    assert result.plan.assignments["E"] == "N1" and result.plan.assignments["W"] == "AD"


def test_the_seed_function_may_read_and_write_every_table_a_reseed_changes():
    """A reseed deletes the event's old plans, but the seed function had no access to the plans table."""
    policies = _template()["Resources"]["SeedEventFunction"]["Properties"]["Policies"]
    granted = {(kind, policy[kind]["TableName"]) for policy in policies for kind in policy}
    for table in ("GuestsTable", "TablesTable", "RulesTable", "PlansTable"):
        assert ("DynamoDBReadPolicy", table) in granted and ("DynamoDBWritePolicy", table) in granted


@pytest.mark.parametrize("function", ["GetLatestPlanFunction", "GetDiffFunction"])
def test_the_plan_readers_may_read_the_event_when_there_is_no_plan(function):
    """On AWS, GET /plans/latest on a new demo copy answered 500: with no plan, the handler
    reads the event (to tell no-event from no-plan), but the role could read only the plans
    table. DynamoDB Local does not enforce IAM, so only the deployed stack showed it."""
    policies = _template()["Resources"][function]["Properties"]["Policies"]
    readable = {policy["DynamoDBReadPolicy"]["TableName"] for policy in policies if "DynamoDBReadPolicy" in policy}
    assert {"GuestsTable", "TablesTable", "RulesTable"} <= readable


def test_sam_local_gets_the_real_table_names():
    """Under sam local, !Ref of a table gave its logical id (e.g. GuestsTable), so every call
    failed with "Cannot do operations on a non-existent table". env.local.json sets the real names."""
    template = _template()
    variables = template["Globals"]["Function"]["Environment"]["Variables"]
    local = json.loads((BACKEND / "env.local.json").read_text())["Parameters"]
    tables = {env: logical_id for env, logical_id in variables.items() if env.endswith("_TABLE")}
    assert len(tables) == 5
    for env, logical_id in tables.items():
        assert local[env] == template["Resources"][logical_id]["Properties"]["TableName"]


def test_the_step_functions_local_copy_uses_the_map_fields_it_reads():
    """Step Functions Local rejected the solve state machine as a syntax error: it reads only the
    older Map fields Iterator and Parameters. The repository keeps ItemProcessor and ItemSelector,
    and scripts/stepfunctions_local.py renames them for the local run only."""
    with _script("stepfunctions_local") as script:
        original = json.loads(script.ASL.read_text())
        local = script.for_stepfunctions_local(json.loads(script.ASL.read_text()))
    maps = [name for name, state in original["States"].items() if state["Type"] == "Map"]
    assert maps
    for name in maps:
        before, after = original["States"][name], local["States"][name]
        assert "ItemProcessor" in before and "ItemProcessor" not in after and "ItemSelector" not in after
        assert after["Iterator"] == {k: v for k, v in before["ItemProcessor"].items() if k != "ProcessorConfig"}
        if "ItemSelector" in before:
            assert after["Parameters"] == before["ItemSelector"]


@pytest.mark.integration
def test_the_local_table_report_says_1_item(dynamodb, capsys, monkeypatch):
    """scripts/show_local_tables.py printed "1 items"."""
    from shaadi.dynamo_store import dynamo_store

    dynamo_store(dynamodb).replace_event("demo", load_event(SAMPLE))  # one apart rule
    with _script("show_local_tables") as script:
        monkeypatch.setattr(script, "dynamodb_resource", lambda: dynamodb)
        monkeypatch.setattr(sys, "argv", ["show_local_tables.py"])
        script.main()
    out = capsys.readouterr().out
    assert re.search(r"-rules: 1 item$", out, re.M), out
    assert re.search(r"-guests: 400 items$", out, re.M), out
    assert not re.search(r"\b1 items\b", out)
