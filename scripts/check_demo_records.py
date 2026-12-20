"""Step 12 of a recorded demo run: compare what the run saw through the API with the items in
DynamoDB Local itself.

    backend/.venv/bin/python scripts/check_demo_records.py --endpoint-url http://127.0.0.1:8000 \\
        docs/demo-runs/run-1.json

The JSON file is the one frontend/e2e-demo/demo-run.spec.ts wrote (scripts/demo_run.sh runs
both). The check reads raw items, without the application's store code, and confirms:

- the plans table holds exactly versions 1 and 2 of the event, saved by the run's solve and
  RSVP executions, with the scores and the seating (a SHA-256 fingerprint of the assignments)
  the API returned;
- the guests table holds exactly the guests seated by plan 2: the 400 originals and the late
  party, and none of the refused request's guests;
- the tables and rules are unchanged;
- the attempts table holds the run's three execution records (solve SUCCEEDED, RSVP SUCCEEDED,
  refused RSVP FAILED) and their attempt items.

It adds what it found to the JSON file under "dynamodb". Reads only, and only from DynamoDB
Local (the same rule as scripts/reset_demo.py). Exit code 0 when every check passes, 1 when
one fails, 2 when it cannot run.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import reset_demo  # noqa: E402  (scripts/ is not a package)
from reset_demo import Refused  # noqa: E402

dynamo_store = reset_demo.dynamo_store


def digest(assignments: Mapping[str, str]) -> str:
    """The same fingerprint as digest() in frontend/e2e-demo/demo-run.spec.ts."""
    lines = [f"{guest}={assignments[guest]}" for guest in sorted(assignments)]
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def _query(table: Any, key: str, value: str) -> list[dict[str, Any]]:
    from boto3.dynamodb.conditions import Key  # pyright: ignore[reportMissingImports]

    items: list[dict[str, Any]] = []
    kwargs: dict[str, Any] = {"KeyConditionExpression": Key(key).eq(value), "ConsistentRead": True}
    while True:
        page = table.query(**kwargs)
        items.extend(dynamo_store.plain(i) for i in page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def check(db: Any, names: Mapping[str, str], event_id: str, run: Mapping[str, Any]) -> dict[str, Any]:
    """Every check, passed or not, and what DynamoDB Local holds."""
    results: list[dict[str, Any]] = []

    def expect(what: str, actual: Any, expected: Any) -> None:
        results.append({"check": what, "ok": actual == expected, "actual": actual, "expected": expected})

    solve_id, rsvp_id, refused_id = run["executions"]
    plans = sorted(_query(db.Table(names["PLANS_TABLE"]), "eventId", event_id), key=lambda p: p["version"])
    expect("plan versions in the plans table", [p["version"] for p in plans], [1, 2])
    by_version = {p["version"]: p for p in plans}
    for version, execution_id, seen in ((1, solve_id, run["plan1"]), (2, rsvp_id, run["plan2"])):
        plan = by_version.get(version, {})
        expect(f"plan {version}: saved by execution", plan.get("executionId"), execution_id)
        expect(f"plan {version}: score", plan.get("score"), seen["score"])
        expect(f"plan {version}: seating fingerprint", digest(plan.get("assignments", {})), seen["digest"])
        expect(f"plan {version}: hard violations", plan.get("metrics", {}).get("hard_violations"), 0)
    plan2 = by_version.get(2, {})
    expect("plan 2: built on version", plan2.get("parentVersion"), 1)
    expect("plan 2: late party's guests", (plan2.get("party") or {}).get("guestIds"), run["plan2"]["partyGuestIds"])
    moves = lambda ms: sorted([m["guest"], m["from_table"], m["to_table"]] for m in ms or [])  # noqa: E731
    expect("plan 2: moved guests", moves((plan2.get("diff") or {}).get("moved")), moves(run["plan2"]["moved"]))

    guests = _query(db.Table(names["GUESTS_TABLE"]), "eventId", event_id)
    expect("guests in the guests table", len(guests), run["plan2"]["finalGuests"])
    expect(
        "guests in the table are exactly plan 2's guests",
        sorted(g["guestId"] for g in guests),
        sorted(plan2.get("assignments", {})),
    )
    party = set(run["plan2"]["partyGuestIds"])
    expect("the late party's guests share one party", len({g["partyId"] for g in guests if g["guestId"] in party}), 1)
    expect("tables in the tables table", len(_query(db.Table(names["TABLES_TABLE"]), "eventId", event_id)), 46)
    expect("rules in the rules table", len(_query(db.Table(names["RULES_TABLE"]), "eventId", event_id)), 1)

    attempts_table = db.Table(names["ATTEMPTS_TABLE"])
    executions = []
    for execution_id, kind, status in ((solve_id, "solve", "SUCCEEDED"), (rsvp_id, "rsvp", "SUCCEEDED"), (refused_id, "rsvp", "FAILED")):
        items = _query(attempts_table, "executionId", execution_id)
        record = next((i for i in items if i["attemptId"] == dynamo_store.EXECUTION_KEY), {})
        attempts = sorted(i["attemptId"] for i in items if i["attemptId"] != dynamo_store.EXECUTION_KEY)
        expect(f"{execution_id}: event, kind and status", [record.get("eventId"), record.get("kind"), record.get("status")], [event_id, kind, status])
        executions.append({"executionId": execution_id, "status": record.get("status"), "attemptItems": len(attempts)})
    survey = reset_demo.survey(db, names, event_id)
    expect("execution records for the event", sorted(str(e["executionId"]) for e in survey["executions"]), sorted(run["executions"]))

    return {
        "ok": all(r["ok"] for r in results),
        "planVersions": [p["version"] for p in plans],
        "guests": len(guests),
        "executions": executions,
        "checks": results,
    }


def main(argv: Sequence[str] | None = None, *, connect: Callable[[str], Any] = reset_demo.dynamodb_local) -> int:
    parser = argparse.ArgumentParser(description="Compare a recorded demo run with DynamoDB Local's items. Reads only.")
    parser.add_argument("run", type=Path, help="the JSON file the demo run wrote")
    parser.add_argument("--endpoint-url", help="DynamoDB Local's address, e.g. http://127.0.0.1:8000")
    args = parser.parse_args(argv)
    os.environ.pop("AWS_PROFILE", None)
    try:
        endpoint = reset_demo.local_endpoint(args.endpoint_url, os.environ)
        run = json.loads(args.run.read_text())
        if not run.get("executions") or "plan2" not in run:
            raise Refused(f"{args.run} is not a finished demo run: it has no executions or plan 2.")
        db = connect(endpoint)
        names = dynamo_store.table_names()
        reset_demo.check_tables(db, names)
        found = check(db, names, run["event"], run)
    except (Refused, OSError, ValueError) as exc:
        print(f"Cannot check the records: {exc}", file=sys.stderr)
        return reset_demo.REFUSED
    for result in found["checks"]:
        mark = "ok  " if result["ok"] else "FAIL"
        detail = "" if result["ok"] else f": found {result['actual']!r}, expected {result['expected']!r}"
        print(f"{mark} {result['check']}{detail}")
    run["dynamodb"] = found
    args.run.write_text(json.dumps(run, indent=2) + "\n")
    print(f"DynamoDB Local {'matches' if found['ok'] else 'does NOT match'} the run: {len(found['checks'])} checks.")
    return reset_demo.DONE if found["ok"] else reset_demo.FAILED


if __name__ == "__main__":
    sys.exit(main())
