"""Reset one demo event in DynamoDB Local to the seed-2026 sample, ready for a fresh demo.

    backend/.venv/bin/python scripts/reset_demo.py --endpoint-url http://127.0.0.1:8000 --event demo
    backend/.venv/bin/python scripts/reset_demo.py --endpoint-url http://127.0.0.1:8000 --event demo --dry-run

For the chosen event it restores the sample's guests, tables and rules (data/sample_event.json:
400 guests in 110 parties, 46 tables, 1 apart rule), deletes the event's plans, and deletes
the event's workflow runs (execution records) with their attempts. Then it reads everything
back and checks it. Every other event is left exactly as it is.

Safety:

* DynamoDB Local only. The endpoint must be given (--endpoint-url, else
  AWS_ENDPOINT_URL_DYNAMODB or AWS_ENDPOINT_URL) and be on this machine (localhost,
  127.x.x.x or ::1). Without one the script stops: it never falls back to AWS. Resetting a
  live AWS environment is not part of this step and is refused.
* It uses dummy credentials, never an AWS profile.
* It never creates or deletes a table. scripts/local_aws_up.sh creates them.
* It refuses while a run of the event is going (an execution RUNNING for less than
  --stale-after minutes). An older RUNNING record is an abandoned run, removed like the rest.
* Attempt records without an execution record cannot be tied to any event, so it keeps
  them and says how many there are (they expire with DynamoDB TTL).
* --dry-run reports what would change and changes nothing.
* Running it again is safe: a reset that stopped halfway is finished by the next one.

Exit status: 0 done (or a dry run), 1 a step or the final check failed (run it again),
2 refused (no local endpoint, missing tables, a run going, bad arguments).
"""

from __future__ import annotations

import argparse
import ipaddress
import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample_event.json"

try:
    from shaadi import dynamo_store
except ImportError:  # not installed in this Python: use the source tree
    sys.path.insert(0, str(ROOT / "backend" / "src"))
    from shaadi import dynamo_store
from shaadi.models import Event, load_event
from shaadi.ports import session_expiry

DONE, FAILED, REFUSED = 0, 1, 2
EVENT_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_")
# What the restored sample must look like (docs/DESIGN.md, "Venue and sample data").
EXPECTED = {
    "guests": 400,
    "parties": 110,
    "tables": 46,
    "elders": 20,
    "wheelchair users": 10,
    "accessible tables": 5,
    "warm tables": 6,
    "draughty tables": 8,
    "normal tables": 32,
    "seat-equivalents needed": 410,
    "seat-equivalents available": 460,
    "apart rules": 1,
    "plans": 0,
}


class Refused(Exception):
    """The reset must not run: nothing was changed."""


def local_endpoint(given: str | None, env: Mapping[str, str]) -> str:
    """The DynamoDB Local endpoint to use, or Refused: never AWS itself."""
    endpoint = (given or env.get("AWS_ENDPOINT_URL_DYNAMODB") or env.get("AWS_ENDPOINT_URL") or "").strip()
    if not endpoint:
        raise Refused(
            "No DynamoDB endpoint was given, and this script only resets DynamoDB Local: it never falls back to "
            "AWS. Give --endpoint-url http://127.0.0.1:8000 (start DynamoDB Local with scripts/local_aws_up.sh)."
        )
    url = urlsplit(endpoint)
    host = (url.hostname or "").lower()
    if url.scheme not in ("http", "https") or not host:
        raise Refused(f"{endpoint!r} is not an http:// endpoint such as http://127.0.0.1:8000.")
    if host.endswith(".amazonaws.com") or host.endswith(".amazonaws.com.cn"):
        raise Refused(
            f"{host} is AWS itself. Resetting a live AWS environment is not part of this step; this script only "
            "resets DynamoDB Local."
        )
    if not _is_loopback(host):
        raise Refused(
            f"{host} is not this machine. This script only resets DynamoDB Local, at localhost, 127.0.0.1 or ::1."
        )
    return endpoint


def _is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def dynamodb_local(endpoint: str) -> Any:
    """A boto3 DynamoDB resource for DynamoDB Local, with dummy credentials and no profile."""
    import boto3  # pyright: ignore[reportMissingImports]

    session = boto3.session.Session(
        aws_access_key_id="local", aws_secret_access_key="local", region_name="ap-south-1"
    )
    return session.resource("dynamodb", endpoint_url=endpoint, config=dynamo_store.client_config())


def summary(event: Event) -> dict[str, int]:
    tables = event.tables
    return {
        "guests": len(event.guests),
        "parties": len(event.parties()),
        "tables": len(tables),
        "elders": sum(g.is_elder for g in event.guests),
        "wheelchair users": sum(g.uses_wheelchair for g in event.guests),
        "accessible tables": sum(t.accessible for t in tables),
        "warm tables": sum(t.zone == "warm" for t in tables),
        "draughty tables": sum(t.zone == "draughty" for t in tables),
        "normal tables": sum(t.zone == "normal" for t in tables),
        "seat-equivalents needed": event.seats_needed,
        "seat-equivalents available": event.total_seats,
        "apart rules": sum(r.type == "apart" for r in event.rules),
    }


def _scan(table: Any, **kwargs: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    while True:
        page = table.scan(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            return items
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _count(table: Any, event_id: str) -> int:
    from boto3.dynamodb.conditions import Key  # pyright: ignore[reportMissingImports]

    total, kwargs = 0, {"KeyConditionExpression": Key("eventId").eq(event_id), "Select": "COUNT"}
    while True:
        page = table.query(**kwargs)
        total += int(page.get("Count", 0))
        if "LastEvaluatedKey" not in page:
            return total
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _started(record: Mapping[str, Any]) -> float | None:
    try:
        return datetime.strptime(str(record.get("startedAt")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC).timestamp()
    except ValueError:
        return None


def survey(db: Any, names: Mapping[str, str], event_id: str) -> dict[str, Any]:
    """What the reset would touch: the event's item counts, its executions and their attempts,
    and the attempt items that belong to no execution record."""
    from boto3.dynamodb.conditions import Attr  # pyright: ignore[reportMissingImports]

    attempts_table = db.Table(names["ATTEMPTS_TABLE"])
    executions = _scan(
        attempts_table,
        FilterExpression=Attr("attemptId").eq(dynamo_store.EXECUTION_KEY) & Attr("eventId").eq(event_id),
    )
    ours = {str(e["executionId"]) for e in executions}
    all_items = _scan(attempts_table, ProjectionExpression="executionId, attemptId")
    with_record = {str(i["executionId"]) for i in all_items if i["attemptId"] == dynamo_store.EXECUTION_KEY}
    attempt_keys = [
        {"executionId": i["executionId"], "attemptId": i["attemptId"]} for i in all_items if str(i["executionId"]) in ours
    ]
    orphans = sum(1 for i in all_items if str(i["executionId"]) not in with_record)
    return {
        "items": {
            "guests": _count(db.Table(names["GUESTS_TABLE"]), event_id),
            "tables": _count(db.Table(names["TABLES_TABLE"]), event_id),
            "rules": _count(db.Table(names["RULES_TABLE"]), event_id),
            "plans": _count(db.Table(names["PLANS_TABLE"]), event_id),
        },
        "executions": executions,
        "attempt_keys": attempt_keys,
        "orphans": orphans,
    }


def check_tables(db: Any, names: Mapping[str, str]) -> None:
    missing = []
    for name in names.values():
        try:
            db.meta.client.describe_table(TableName=name)
        except Exception as exc:
            if getattr(exc, "response", {}).get("Error", {}).get("Code") == "ResourceNotFoundException":
                missing.append(name)
            else:
                raise
    if missing:
        raise Refused(
            f"Missing table{'s' if len(missing) > 1 else ''}: {', '.join(missing)}. This script never creates or "
            "deletes tables: create them with scripts/local_aws_up.sh."
        )


def verify(store: Any, event_id: str, sample: Event, executions_left: int) -> list[str]:
    """Problems with the restored event; empty when it is exactly the sample, with no plans."""
    problems = []
    stored = store.load_event(event_id)
    if stored is None:
        return [f"event {event_id!r} is not there after the restore"]
    if stored != sample:
        problems.append("the stored guests, tables or rules differ from data/sample_event.json")
    found = {**summary(stored), "plans": 0 if store.latest_plan(event_id) is None else 1}
    for name, expected in EXPECTED.items():
        if found[name] != expected:
            problems.append(f"{name}: expected {expected}, found {found[name]}")
    if executions_left:
        problems.append(f"{executions_left} execution record(s) of the event are still there")
    return problems


def reset(
    db: Any,
    event_id: str,
    *,
    dry_run: bool = False,
    stale_after_s: float = 15 * 60,
    now: Callable[[], float] = time.time,
    out: Callable[[str], None] = print,
) -> int:
    names = dynamo_store.table_names()
    check_tables(db, names)
    sample = load_event(SAMPLE)
    before = survey(db, names, event_id)

    running = [e for e in before["executions"] if e.get("status") == "RUNNING"]
    active = [e for e in running if (_started(e) or 0) > now() - stale_after_s]
    if active:
        ids = ", ".join(sorted(str(e["executionId"]) for e in active))
        raise Refused(
            f"A run of event {event_id!r} is going ({ids}). Wait for it to end, then reset. (A run still marked "
            f"RUNNING after {stale_after_s / 60:g} minutes is treated as abandoned.)"
        )

    items = before["items"]
    out(f"Event {event_id!r} now: {items['guests']} guests, {items['tables']} tables, {items['rules']} rules, {items['plans']} plans.")
    out(
        f"Its runs: {len(before['executions'])} execution record(s)"
        + (f", {len(running)} abandoned while RUNNING" if running else "")
        + f", with {len(before['attempt_keys']) - len(before['executions'])} attempt record(s)."
    )
    if before["orphans"]:
        out(
            f"Kept: {before['orphans']} attempt record(s) without an execution record, so their event is unknown; "
            "DynamoDB TTL deletes them 7 days after they were written."
        )
    if dry_run:
        out(
            f"Dry run: would restore the sample under {event_id!r}, delete {items['plans']} plan(s) and "
            f"{len(before['attempt_keys'])} run item(s). Nothing was changed."
        )
        return DONE

    store = dynamo_store.dynamo_store(db)
    # A demo session's items keep expiring (DynamoDB TTL); every other event's never do.
    replaced = store.replace_event(event_id, sample, expires_at=session_expiry(event_id))
    with db.Table(names["ATTEMPTS_TABLE"]).batch_writer() as batch:
        for key in before["attempt_keys"]:
            batch.delete_item(Key=key)

    after = survey(db, names, event_id)
    problems = verify(store, event_id, sample, len(after["executions"]))
    if problems:
        for problem in problems:
            out(f"Check failed: {problem}")
        out("The reset did not finish cleanly. Run it again.")
        return FAILED
    counts = summary(sample)
    out(
        f"Restored event {event_id!r}: {counts['guests']} guests in {counts['parties']} parties ({counts['elders']} elders, "
        f"{counts['wheelchair users']} wheelchair users), {counts['tables']} tables ({counts['warm tables']} warm, "
        f"{counts['normal tables']} normal, {counts['draughty tables']} draughty; {counts['accessible tables']} accessible), "
        f"{counts['apart rules']} apart rule, {counts['seat-equivalents needed']} of {counts['seat-equivalents available']} "
        "seat-equivalents needed, 0 plans."
    )
    out(
        f"Removed: {items['plans']} plan(s), {replaced - items['plans']} other old item(s), "
        f"{len(before['executions'])} execution record(s) and "
        f"{len(before['attempt_keys']) - len(before['executions'])} attempt record(s). Other events were not touched."
    )
    out("Checked: the stored event is the sample, with every count as expected.")
    return DONE


def main(argv: Sequence[str] | None = None, *, connect: Callable[[str], Any] = dynamodb_local) -> int:
    parser = argparse.ArgumentParser(description="Reset one demo event in DynamoDB Local to the seed-2026 sample.")
    parser.add_argument("--event", default="demo", help="the event to reset (default demo)")
    parser.add_argument("--endpoint-url", help="DynamoDB Local, e.g. http://127.0.0.1:8000 (or AWS_ENDPOINT_URL_DYNAMODB)")
    parser.add_argument("--dry-run", action="store_true", help="report what would change, and change nothing")
    parser.add_argument(
        "--stale-after",
        type=float,
        default=15,
        metavar="MINUTES",
        help="treat a run still RUNNING after this many minutes as abandoned (default 15)",
    )
    args = parser.parse_args(argv)
    if not args.event or len(args.event) > 64 or not set(args.event) <= EVENT_ID_CHARS:
        print("--event must be 1 to 64 letters, digits, '-' or '_'.", file=sys.stderr)
        return REFUSED
    for name in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        os.environ.pop(name, None)  # never a real account's credentials
    try:
        endpoint = local_endpoint(args.endpoint_url, os.environ)
        print(f"DynamoDB Local at {endpoint}.")
        return reset(connect(endpoint), args.event, dry_run=args.dry_run, stale_after_s=args.stale_after * 60)
    except Refused as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return REFUSED
    except Exception as exc:  # a lost connection, a failed write: nothing is left half-explained
        print(f"The reset stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        print("Run it again: a reset that stopped halfway is finished by the next one.", file=sys.stderr)
        return FAILED


if __name__ == "__main__":
    raise SystemExit(main())
