# Shaadi Seating Solver: HTTP API

This is the contract the frontend follows. Every example below is a real request and response from the 400-guest sample event, with long lists cut short. A test (`backend/tests/test_api_docs.py`) runs the examples in this file in order against the handlers and checks that each response has the documented status code and the same shape: the same keys, with values of the same types.

## Base URL

| Where | Base URL |
|---|---|
| Local dev server | `http://localhost:8787`. Start it with `backend/.venv/bin/python scripts/dev_server.py --seed demo`. |
| AWS | The `ApiUrl` output of the `shaadi-seating-solver` stack, e.g. `https://abc123.execute-api.ap-south-1.amazonaws.com`. Not deployed yet: see `docs/AWS_HANDOFF.md`. |

## Conventions

- **JSON in, JSON out.** Send `Content-Type: application/json` with a body. Responses are always JSON.
- **CORS.** Every response allows any origin (`Access-Control-Allow-Origin: *`) for `GET`, `POST` and `OPTIONS` with the `content-type` header. Set `CORS_ALLOW_ORIGIN` to allow only the frontend's origin.
- **Event ids** (`{eventId}`) are 1 to 64 letters, digits, `-` or `_`.
- **Field names.** Fields the API adds are camelCase (`eventId`, `parentVersion`). The solver's own structures (`metrics`, `diff`, guests, tables and rules) keep their snake_case keys.
- **Times** are ISO 8601 in UTC, e.g. `2026-12-19T17:48:12Z`.
- **Seat-equivalents.** A wheelchair user takes 2 seat-equivalents at a table. Seat counts, loads and occupancy all count seat-equivalents.
- **Plan versions** count 1, 2, 3, ... per event. A solve saves the next version, and a late RSVP saves the version after the plan it built on. Seeding an event again deletes its plans.
- **Unknown fields are refused** with a 400, so a typo never passes silently.
- **Bodies** may be at most 16 KB.

### Long-running work: solve and RSVP

`POST /events/{eventId}/solve` and `POST /events/{eventId}/rsvp` answer at once with `202 Accepted` and an **execution**. Poll `GET /executions/{executionId}` (once a second is plenty) until `status` is no longer `RUNNING`:

| `status` | Meaning |
|---|---|
| `RUNNING` | Still working. `result` and `error` are `null`. |
| `SUCCEEDED` | Done. `result` says which plan version was saved. Fetch it with `GET /events/{eventId}/plans/latest`. |
| `FAILED` | Nothing was saved, and the previous plan is unchanged. `error` is a sentence for the organiser that says why. |

Each run makes several independent, seeded **attempts** in parallel and keeps the best. On this machine the attempts run in worker processes. On AWS, Step Functions will run them in a Map state (not built yet).

### Errors

Every error has the same shape:

```json
{"error": {"code": "not_found", "message": "There is no event 'nobody'. Create it with POST /events/nobody/seed."}}
```

| HTTP status | `code` | When |
|---|---|---|
| 400 | `invalid_request` | A malformed id, a body that is not a JSON object, an unknown field, or a value out of range. |
| 404 | `not_found` | No such event, plan version, execution or route. |
| 409 | `conflict` | The request needs something that is not there yet, e.g. an RSVP before the first plan. |
| 413 | `payload_too_large` | The body is over 16 KB. |
| 500 | `internal_error` | A bug. The message says so; the details are only in the server logs. |

---

## GET /health

Shows that the API is up and which adapters it uses (`store`: `memory` or `dynamodb`; `workflow`: `local` or `aws`). It reads nothing from storage.

<!-- example: health request -->
```http
GET /health
```

<!-- example: health response 200 -->
```json
{
  "status": "ok",
  "service": "shaadi-seating-solver",
  "store": "memory",
  "workflow": "local",
  "time": "2026-12-19T18:23:54Z"
}
```

## POST /events/{eventId}/seed

Loads the sample event (400 guests in 110 parties, 46 tables) under `eventId`. This replaces the event's guests, tables and rules, and deletes its plans. `replacedItems` counts what was deleted. The request takes no body.

<!-- example: seed request -->
```http
POST /events/demo/seed
```

<!-- example: seed response 200 -->
```json
{
  "eventId": "demo",
  "seeded": true,
  "counts": {
    "guests": 400,
    "parties": 110,
    "tables": 46,
    "rules": 1,
    "seatsNeeded": 410,
    "seats": 460
  },
  "replacedItems": 0
}
```

`seatsNeeded` counts seat-equivalents: 400 guests, 10 of them in wheelchairs, need 410.

## GET /events/{eventId}

Returns the event's guests, tables and rules, in the same shape as `data/sample_event.json`. Below, `guests` (400) and `tables` (46) are cut to their first three.

- `zone` is `warm`, `normal` or `draughty`.
- `x` and `y` are the table's position in the hall, in metres.
- `is_elder` is true from age 70.
- An `apart` rule names two guests who must sit at different tables.

<!-- example: event request -->
```http
GET /events/demo
```

<!-- example: event response 200 -->
```json
{
  "eventId": "demo",
  "counts": {
    "guests": 400,
    "parties": 110,
    "tables": 46,
    "rules": 1,
    "seatsNeeded": 410,
    "seats": 460
  },
  "guests": [
    {
      "id": "G001",
      "name": "Lata Das",
      "party_id": "P001",
      "age": 85,
      "is_elder": true,
      "uses_wheelchair": true
    },
    {
      "id": "G002",
      "name": "Arjun Arora",
      "party_id": "P002",
      "age": 50,
      "is_elder": false,
      "uses_wheelchair": false
    },
    {
      "id": "G003",
      "name": "Priya Arora",
      "party_id": "P002",
      "age": 50,
      "is_elder": false,
      "uses_wheelchair": false
    }
  ],
  "tables": [
    {"id": "T01", "capacity": 10, "zone": "warm", "accessible": true, "x": 10.0, "y": 12.0},
    {"id": "T02", "capacity": 10, "zone": "warm", "accessible": true, "x": 20.0, "y": 12.0},
    {"id": "T03", "capacity": 10, "zone": "warm", "accessible": false, "x": 30.0, "y": 12.0}
  ],
  "rules": [{"type": "apart", "guest_ids": ["G375", "G081"]}]
}
```

## POST /events/{eventId}/solve

Starts seating the event. Every field is optional:

| Field | Default | Range | Meaning |
|---|---|---|---|
| `attempts` | 4 | 1 to 8 | Independent solver runs, in parallel; the best one is kept. |
| `seconds` | 5 | 0 to 60 | Time budget for each attempt. 0 gives the greedy start alone. |
| `seed` | 1 | 0 to 2147483647 | Attempt *i* uses seed `seed + i`. The same input gives the same plan. |

Answers `202` with the new execution. If the event does not exist, it answers `404`.

<!-- example: solve request -->
```http
POST /events/demo/solve
Content-Type: application/json

{"attempts": 4, "seconds": 5, "seed": 1}
```

<!-- example: solve response 202 -->
```json
{
  "executionId": "solve-342ce919f8e74968a672e0ec577b88b8",
  "eventId": "demo",
  "kind": "solve",
  "status": "RUNNING",
  "startedAt": "2026-12-19T18:23:54Z",
  "finishedAt": null,
  "input": {"attempts": 4, "seconds": 5, "seed": 1},
  "result": null,
  "error": null
}
```

## GET /executions/{executionId}

Returns a solve or RSVP run. When it has succeeded, `result` holds the saved plan's `version` and `score`, the winning attempt (`bestAttempt`), and a summary of every attempt.

The best attempt is the one with the lowest total penalty. Ties go to fewer split families, then more wheelchair-using elders at warm tables, then more elders at warm tables, then a shorter split distance, then the lower attempt number.

<!-- example: solve-done request -->
```http
GET /executions/solve-342ce919f8e74968a672e0ec577b88b8
```

<!-- example: solve-done response 200 -->
```json
{
  "executionId": "solve-342ce919f8e74968a672e0ec577b88b8",
  "eventId": "demo",
  "kind": "solve",
  "status": "SUCCEEDED",
  "startedAt": "2026-12-19T18:23:54Z",
  "finishedAt": "2026-12-19T18:23:55Z",
  "input": {"attempts": 4, "seconds": 5, "seed": 1},
  "result": {
    "version": 1,
    "score": 104,
    "bestAttempt": 0,
    "attempts": [
      {
        "attempt": 0,
        "seed": 1,
        "status": "solved",
        "score": 104,
        "reasons": [],
        "metrics": {
          "hard_violations": 0,
          "families_split": 0,
          "elders_at_warm": 18,
          "wheelchair_elders_at_warm": 4,
          "split_distance_m": 0.0,
          "iterations": 1250000,
          "stopped_by": "iterations",
          "solve_seconds": 0.941
        }
      },
      {
        "attempt": 1,
        "seed": 2,
        "status": "solved",
        "score": 104,
        "reasons": [],
        "metrics": {
          "hard_violations": 0,
          "families_split": 0,
          "elders_at_warm": 18,
          "wheelchair_elders_at_warm": 4,
          "split_distance_m": 0.0,
          "iterations": 1250000,
          "stopped_by": "iterations",
          "solve_seconds": 0.951
        }
      },
      {
        "attempt": 2,
        "seed": 3,
        "status": "solved",
        "score": 104,
        "reasons": [],
        "metrics": {
          "hard_violations": 0,
          "families_split": 0,
          "elders_at_warm": 18,
          "wheelchair_elders_at_warm": 4,
          "split_distance_m": 0.0,
          "iterations": 1250000,
          "stopped_by": "iterations",
          "solve_seconds": 0.944
        }
      },
      {
        "attempt": 3,
        "seed": 4,
        "status": "solved",
        "score": 132,
        "reasons": [],
        "metrics": {
          "hard_violations": 0,
          "families_split": 0,
          "elders_at_warm": 17,
          "wheelchair_elders_at_warm": 4,
          "split_distance_m": 0.0,
          "iterations": 1250000,
          "stopped_by": "iterations",
          "solve_seconds": 0.95
        }
      }
    ]
  },
  "error": null
}
```

`metrics.stopped_by` is `iterations` when an attempt ran its full planned search (seconds × 250,000 iterations), and `time` when the time budget cut it short.

## GET /events/{eventId}/plans/latest

Returns the plan with the highest version. If the event has no plan yet, it answers `404`. Below, `assignments` (guest id to table id, one entry per guest) is cut to its first three entries.

- `score` is the total soft penalty: `metrics.elder_warmth_penalty` + `metrics.party_split_penalty` + `metrics.seat_imbalance_penalty`. Lower is better.
- `metrics.occupancy` maps a table load, in seat-equivalents, to the number of tables with that load.
- `metrics.hard_violations` is always 0, because a plan that breaks a hard rule is never saved.
- For a plan from a solve, `parentVersion`, `party` and `diff` are `null`. For a plan from an RSVP, see the RSVP section below.

<!-- example: latest-solve request -->
```http
GET /events/demo/plans/latest
```

<!-- example: latest-solve response 200 -->
```json
{
  "eventId": "demo",
  "version": 1,
  "kind": "solve",
  "createdAt": "2026-12-19T18:23:55Z",
  "executionId": "solve-342ce919f8e74968a672e0ec577b88b8",
  "parentVersion": null,
  "stage": "solve",
  "attempt": 0,
  "party": null,
  "diff": null,
  "status": "solved",
  "score": 104,
  "metrics": {
    "hard_violations": 0,
    "guests_seated": 400,
    "guests_total": 400,
    "seat_equivalents_used": 410,
    "seats_total": 460,
    "elders_total": 20,
    "elders_at_warm": 18,
    "elders_at_normal": 2,
    "elders_at_draughty": 0,
    "wheelchair_elders_total": 4,
    "wheelchair_elders_at_warm": 4,
    "wheelchair_total": 10,
    "wheelchair_at_accessible": 10,
    "wheelchair_ok": true,
    "apart_rules_total": 1,
    "apart_rules_satisfied": 1,
    "uncles_apart": true,
    "parties_total": 110,
    "parties_kept_together": 110,
    "parties_kept_together_pct": 100.0,
    "families_split": 0,
    "split_distance_m": 0.0,
    "tables_used": 46,
    "occupancy": {"10": 6, "9": 30, "8": 10},
    "elder_warmth_penalty": 80,
    "party_split_penalty": 0,
    "seat_imbalance_penalty": 24,
    "score": 104,
    "greedy_score": 272,
    "seed": 1,
    "time_budget_s": 5.0,
    "planned_iterations": 1250000,
    "iterations": 1250000,
    "accepted_moves": 60893,
    "stopped_by": "iterations",
    "solve_seconds": 0.941
  },
  "reasons": [],
  "assignments": {"G001": "T02", "G002": "T26", "G003": "T26"}
}
```

## POST /events/{eventId}/rsvp

Seats a late party in the latest plan, moving as few already-seated guests as possible. Elders and wheelchair users move only if there is no other way. The new guests get the next free ids (here `G401` to `G405`, party `P111`), named `"<party> #1"`, `"<party> #2"` and so on.

| Field | Default | Range | Meaning |
|---|---|---|---|
| `party` | required | 1 to 80 characters | The party's name. |
| `size` | required | 1 to 20 | Number of guests. |
| `ages` | everyone 35 | `size` whole numbers, 0 to 120 | One age per guest, in order. 70 or more is an elder. |
| `wheelchair` | 0 | 0 to `size` | How many guests use a wheelchair: the first ones listed. |
| `attempts` | 2 | 1 to 8 | As for a solve. |
| `seconds` | 3 | 0 to 60 | As for a solve. |
| `seed` | 1 | 0 to 2147483647 | As for a solve. |

Answers `202` with the new execution. If the event has no plan yet, it answers `409`; if the event does not exist, `404`. If two changes race, the second fails with a readable error and nothing of it is saved.

<!-- example: rsvp request -->
```http
POST /events/demo/rsvp
Content-Type: application/json

{"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1}
```

<!-- example: rsvp response 202 -->
```json
{
  "executionId": "rsvp-ff3933a133e24d63bf0a581d85e5c6b1",
  "eventId": "demo",
  "kind": "rsvp",
  "status": "RUNNING",
  "startedAt": "2026-12-19T18:23:55Z",
  "finishedAt": null,
  "input": {
    "party": "Sharma family",
    "size": 5,
    "ages": [72, 45, 43, 12, 9],
    "wheelchair": 1,
    "attempts": 2,
    "seconds": 3,
    "seed": 1
  },
  "result": null,
  "error": null
}
```

The execution, once it has succeeded. The best attempt moves the fewest elders and wheelchair users, then keeps the late party at one table, else at two close tables (only while at most 6 seated guests move), then moves the fewest guests, then has the lowest total penalty, then wins the same tie-breakers as a solve. In each attempt's metrics, `new_party_tables` lists the late party's tables and `together_rank` is 0 for one table, 1 for two close tables and 2 otherwise. `movedCount` counts previously seated guests whose table changed; new guests never count.

<!-- example: rsvp-done request -->
```http
GET /executions/rsvp-ff3933a133e24d63bf0a581d85e5c6b1
```

<!-- example: rsvp-done response 200 -->
```json
{
  "executionId": "rsvp-ff3933a133e24d63bf0a581d85e5c6b1",
  "eventId": "demo",
  "kind": "rsvp",
  "status": "SUCCEEDED",
  "startedAt": "2026-12-19T18:23:55Z",
  "finishedAt": "2026-12-19T18:23:55Z",
  "input": {
    "party": "Sharma family",
    "size": 5,
    "ages": [72, 45, 43, 12, 9],
    "wheelchair": 1,
    "attempts": 2,
    "seconds": 3,
    "seed": 1
  },
  "result": {
    "version": 2,
    "parentVersion": 1,
    "score": 208,
    "movedCount": 3,
    "protectedMoved": 0,
    "stage": "keeping the party together (2 close tables)",
    "party": {
      "name": "Sharma family",
      "partyId": "P111",
      "guestIds": ["G401", "G402", "G403", "G404", "G405"]
    },
    "bestAttempt": 0,
    "attempts": [
      {
        "attempt": 0,
        "seed": 1,
        "status": "repaired",
        "score": 208,
        "reasons": [],
        "metrics": {
          "hard_violations": 0,
          "families_split": 1,
          "elders_at_warm": 18,
          "wheelchair_elders_at_warm": 4,
          "split_distance_m": 14.1,
          "moved_count": 3,
          "protected_moved": 0,
          "together_rank": 1,
          "new_party_tables": ["T07", "T16"],
          "iterations": 0,
          "stopped_by": "iterations",
          "solve_seconds": 0.013
        },
        "stage": "keeping the party together (2 close tables)"
      },
      {
        "attempt": 1,
        "seed": 2,
        "status": "repaired",
        "score": 208,
        "reasons": [],
        "metrics": {
          "hard_violations": 0,
          "families_split": 1,
          "elders_at_warm": 18,
          "wheelchair_elders_at_warm": 4,
          "split_distance_m": 14.1,
          "moved_count": 3,
          "protected_moved": 0,
          "together_rank": 1,
          "new_party_tables": ["T07", "T16"],
          "iterations": 0,
          "stopped_by": "iterations",
          "solve_seconds": 0.013
        },
        "stage": "keeping the party together (2 close tables)"
      }
    ]
  },
  "error": null
}
```

The plan it saved is now the latest. Compared with a solve's plan, `parentVersion` names the plan it built on, `party` names the late party, `stage` says which repair stage seated them, and `diff` lists the new guests' tables and every moved guest. Here the family could not sit at one table. The wheelchair user (an elder) needs an accessible table, and elders' and wheelchair users' families fill the accessible tables; they never move. So the family sits at two neighbouring tables: the elder and one relative at accessible table T07, the other three at T16. To make room, 3 guests moved, each with their whole party: one single guest from T07 and a party of two from T16. No family was split and no elder or wheelchair user moved.

<!-- example: latest-rsvp request -->
```http
GET /events/demo/plans/latest
```

<!-- example: latest-rsvp response 200 -->
```json
{
  "eventId": "demo",
  "version": 2,
  "kind": "rsvp",
  "createdAt": "2026-12-19T18:23:55Z",
  "executionId": "rsvp-ff3933a133e24d63bf0a581d85e5c6b1",
  "parentVersion": 1,
  "stage": "keeping the party together (2 close tables)",
  "attempt": 0,
  "party": {
    "name": "Sharma family",
    "partyId": "P111",
    "guestIds": ["G401", "G402", "G403", "G404", "G405"]
  },
  "diff": {
    "added": [
      {"guest": "G401", "table": "T07"},
      {"guest": "G402", "table": "T07"},
      {"guest": "G403", "table": "T16"},
      {"guest": "G404", "table": "T16"},
      {"guest": "G405", "table": "T16"}
    ],
    "moved": [
      {"guest": "G199", "from_table": "T07", "to_table": "T17"},
      {"guest": "G200", "from_table": "T16", "to_table": "T35"},
      {"guest": "G201", "from_table": "T16", "to_table": "T35"}
    ],
    "moved_count": 3
  },
  "status": "solved",
  "score": 208,
  "metrics": {
    "hard_violations": 0,
    "guests_seated": 405,
    "guests_total": 405,
    "seat_equivalents_used": 416,
    "seats_total": 460,
    "elders_total": 21,
    "elders_at_warm": 18,
    "elders_at_normal": 3,
    "elders_at_draughty": 0,
    "wheelchair_elders_total": 5,
    "wheelchair_elders_at_warm": 4,
    "wheelchair_total": 11,
    "wheelchair_at_accessible": 11,
    "wheelchair_ok": true,
    "apart_rules_total": 1,
    "apart_rules_satisfied": 1,
    "uncles_apart": true,
    "parties_total": 111,
    "parties_kept_together": 110,
    "parties_kept_together_pct": 99.1,
    "families_split": 1,
    "split_distance_m": 14.1,
    "tables_used": 46,
    "occupancy": {"10": 9, "9": 30, "8": 7},
    "elder_warmth_penalty": 120,
    "party_split_penalty": 60,
    "seat_imbalance_penalty": 28,
    "score": 208,
    "previous_score": 104,
    "moved_count": 3,
    "protected_moved": 0,
    "new_party_tables": ["T07", "T16"],
    "together_rank": 1,
    "repair_stage": "keeping the party together (2 close tables)",
    "seed": 1,
    "time_budget_s": 3.0,
    "planned_iterations": 0,
    "iterations": 0,
    "accepted_moves": 0,
    "stopped_by": "iterations",
    "solve_seconds": 0.013
  },
  "reasons": [],
  "assignments": {"G001": "T02", "G002": "T26", "G003": "T26"}
}
```

## GET /events/{eventId}/diff

Compares two plan versions: guests `added` (in `to` only), `moved` (at a different table) and `removed` (in `from` only). Both query parameters are optional. `to` defaults to the latest version, and `from` to the version `to` was built on (for a solve, the version before). If there is nothing to compare, for example when there is only version 1, it answers `404`.

<!-- example: diff request -->
```http
GET /events/demo/diff?from=1&to=2
```

<!-- example: diff response 200 -->
```json
{
  "eventId": "demo",
  "from": 1,
  "to": 2,
  "diff": {
    "added": [
      {"guest": "G401", "table": "T07"},
      {"guest": "G402", "table": "T07"},
      {"guest": "G403", "table": "T16"},
      {"guest": "G404", "table": "T16"},
      {"guest": "G405", "table": "T16"}
    ],
    "moved": [
      {"guest": "G199", "from_table": "T07", "to_table": "T17"},
      {"guest": "G200", "from_table": "T16", "to_table": "T35"},
      {"guest": "G201", "from_table": "T16", "to_table": "T35"}
    ],
    "removed": [],
    "moved_count": 3
  }
}
```

---

## Error examples

A value out of range:

<!-- example: bad-solve request -->
```http
POST /events/demo/solve
Content-Type: application/json

{"attempts": 12}
```

<!-- example: bad-solve response 400 -->
```json
{"error": {"code": "invalid_request", "message": "attempts must be a whole number from 1 to 8."}}
```

An event that does not exist:

<!-- example: no-event request -->
```http
GET /events/nobody
```

<!-- example: no-event response 404 -->
```json
{
  "error": {
    "code": "not_found",
    "message": "There is no event 'nobody'. Create it with POST /events/nobody/seed."
  }
}
```

An RSVP for an event that has been seeded but not solved:

<!-- example: rsvp-no-plan request setup=seed:new-wedding -->
```http
POST /events/new-wedding/rsvp
Content-Type: application/json

{"party": "Sharma family", "size": 5}
```

<!-- example: rsvp-no-plan response 409 -->
```json
{
  "error": {
    "code": "conflict",
    "message": "Event 'new-wedding' has no seating plan yet. Solve it first with POST /events/new-wedding/solve."
  }
}
```

A run that fails. Here the event `small-hall` has the sample's guests but only 10 tables. The solve is accepted, and the execution then ends `FAILED` with the reason, and nothing is saved:

<!-- example: fail-start request setup=small-hall:small-hall -->
```http
POST /events/small-hall/solve
Content-Type: application/json

{"attempts": 2, "seconds": 1}
```

<!-- example: fail-start response 202 -->
```json
{
  "executionId": "solve-f77d387c3154420cacffdf48924a5c75",
  "eventId": "small-hall",
  "kind": "solve",
  "status": "RUNNING",
  "startedAt": "2026-12-19T18:23:55Z",
  "finishedAt": null,
  "input": {"attempts": 2, "seconds": 1, "seed": 1},
  "result": null,
  "error": null
}
```

<!-- example: fail-done request -->
```http
GET /executions/solve-f77d387c3154420cacffdf48924a5c75
```

<!-- example: fail-done response 200 -->
```json
{
  "executionId": "solve-f77d387c3154420cacffdf48924a5c75",
  "eventId": "small-hall",
  "kind": "solve",
  "status": "FAILED",
  "startedAt": "2026-12-19T18:23:55Z",
  "finishedAt": "2026-12-19T18:23:55Z",
  "input": {"attempts": 2, "seconds": 1, "seed": 1},
  "result": null,
  "error": "The event cannot be seated without breaking a hard rule: Not enough seats: 410 seat-equivalents are needed for 400 guests, 10 wheelchair users counting as 2, but the tables hold only 100 seats (10 tables). Add at least 310 seats."
}
```
