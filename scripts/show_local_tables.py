"""Show what is in DynamoDB Local: every table's item count and a few items.

    backend/.venv/bin/python scripts/show_local_tables.py [eventId]

Reads only, and only from DynamoDB Local on this machine (http://localhost:8000).
"""

from __future__ import annotations

import os
import sys

ENDPOINT = "http://localhost:8000"
os.environ.update(
    AWS_ENDPOINT_URL=ENDPOINT,
    AWS_ACCESS_KEY_ID="local",
    AWS_SECRET_ACCESS_KEY="local",
    AWS_DEFAULT_REGION="ap-south-1",
    AWS_CONFIG_FILE=os.devnull,
    AWS_SHARED_CREDENTIALS_FILE=os.devnull,
)
for name in ("AWS_PROFILE", "AWS_SESSION_TOKEN"):
    os.environ.pop(name, None)

from shaadi.dynamo_store import dynamodb_resource, plain, table_names  # noqa: E402


def count(table) -> int:
    total, kwargs = 0, {"Select": "COUNT"}
    while True:
        page = table.scan(**kwargs)
        total += page["Count"]
        if "LastEvaluatedKey" not in page:
            return total
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def main() -> None:
    db = dynamodb_resource()
    print(f"DynamoDB Local at {ENDPOINT}: {', '.join(db.meta.client.list_tables()['TableNames'])}")
    event_id = sys.argv[1] if len(sys.argv) > 1 else None
    for env, name in table_names().items():
        table = db.Table(name)
        n = count(table)
        print(f"\n{name}: {n} item{'' if n == 1 else 's'}")
        if name.endswith("plans"):
            for item in sorted(table.scan()["Items"], key=lambda i: (i["eventId"], int(i["version"]))):
                if event_id and item["eventId"] != event_id:
                    continue
                m = plain(item["metrics"])
                print(
                    f"  {item['eventId']} v{int(item['version'])} {item['kind']:<5} score {plain(item['score'])}, "
                    f"{len(item['assignments'])} guests seated, hard violations {m['hard_violations']}, "
                    f"stage {item['stage']!r}"
                )
        elif name.endswith("attempts"):
            for item in sorted(table.scan()["Items"], key=lambda i: (i["executionId"], i["attemptId"]))[:8]:
                what = item.get("status")
                extra = f"score {plain(item.get('score'))}" if item["attemptId"] != "execution" else f"kind {item['kind']}"
                print(f"  {item['executionId']} {item['attemptId']}: {what}, {extra}")
        else:
            key = {"guests": "guestId", "tables": "tableId", "rules": "ruleId", "desk": "itemId"}[name.rsplit("-", 1)[1]]
            items = table.scan(Limit=3)["Items"]
            for item in items:
                shown = {k: plain(item[k]) for k in ("eventId", key, "name", "age", "zone", "capacity", "type") if k in item}
                print(f"  {shown}")


if __name__ == "__main__":
    main()
