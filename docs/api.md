# Shaadi Seating Solver: HTTP API

This is the contract the frontend follows. Every example below is a real request and response from the 400-guest sample event, with long lists cut short. A test (`backend/tests/test_api_docs.py`) runs the examples in this file in order against the handlers and checks that each response has the documented status code and the same shape: the same keys, with values of the same types.

## Base URL

| Where | Base URL |
|---|---|
| Local dev server | `http://localhost:8787`. Start it with `backend/.venv/bin/python scripts/dev_server.py --seed demo`. Data in memory. |
| SAM CLI + DynamoDB Local | `http://127.0.0.1:3000`. Start it with `scripts/local_aws_up.sh` and `scripts/sam_local_api.sh` (see `docs/DEMO_CHECKLIST.md`). The Lambda handlers run in containers, with the data in DynamoDB Local. |
| AWS | The `ApiUrl` output of the `shaadi-seating-solver` stack, e.g. `https://abc123.execute-api.ap-south-1.amazonaws.com`. Not deployed yet: see `docs/AWS_HANDOFF.md`. |

## Conventions

- **JSON in, JSON out.** Send `Content-Type: application/json` with a body. Responses are always JSON.
- **CORS.** `CORS_ALLOW_ORIGIN` is `*` (the dev server's default) or a comma-separated list of exact origins. A request from a listed origin gets that origin back in `Access-Control-Allow-Origin` (with `Vary: Origin`), for `GET`, `POST` and `OPTIONS` with the `content-type` header; a request from any other origin gets no CORS headers, so a browser keeps the answer from the page. In `sam local`, the handlers' answers allow the local frontend's origins (`backend/env.local.json`), but the SAM CLI answers the browser's preflight (`OPTIONS`) itself, from the template's CORS configuration, which allows only the `AllowedOrigin` parameter's default, `http://localhost:5173`: open the page at that address, not at `127.0.0.1`. On AWS, API Gateway answers CORS itself and allows only the stack's `AllowedOrigin` parameter, the web app's URL, never `*`. CORS protects browsers' users; it is not authentication.
- **Event ids** (`{eventId}`) are 1 to 64 letters, digits, `-` or `_`.
- **Field names.** Fields the API adds are camelCase (`eventId`, `parentVersion`). The solver's own structures (`metrics`, `diff`, guests, tables and rules) keep their snake_case keys.
- **Times** are ISO 8601 in UTC, e.g. `2026-12-19T17:48:12Z`.
- **Seat-equivalents.** A wheelchair user takes 2 seat-equivalents at a table. Seat counts, loads and occupancy all count seat-equivalents.
- **Plan versions** count 1, 2, 3, ... per event. A solve saves the next version, and a late RSVP saves the version after the plan it built on. Seeding an event again deletes its plans.
- **Unknown fields are refused** with a 400, so a typo never passes silently.
- **Bodies** may be at most 16 KB (128 KB for a venue or a guest list), and must be standard JSON: a field given twice, `NaN` or `Infinity` is refused with a 400.

### Long-running work: solve and RSVP

`POST /events/{eventId}/solve` and `POST /events/{eventId}/rsvp` answer at once with `202 Accepted` and an **execution**. Poll `GET /executions/{executionId}` (once a second is plenty) until `status` is no longer `RUNNING`:

| `status` | Meaning |
|---|---|
| `RUNNING` | Still working. `result` and `error` are `null`. |
| `SUCCEEDED` | Done. `result` says which plan version was saved. Fetch it with `GET /events/{eventId}/plans/latest`. |
| `FAILED` | `error` is a sentence for the organiser that says why, and what happened to the data. Usually nothing was saved and the previous plan is unchanged. Only a failure while saving leaves that unknown, and then `error` says so: reload the latest plan to check before trying again. |

In `sam local` (and in any Lambda function with `WORKFLOW_BACKEND=local`) the function runs the whole workflow before it answers, because a Lambda function cannot keep working after its response: the `202` then comes once the run has finished, and the first poll finds its end state.

Each run makes several independent, seeded **attempts** in parallel and keeps the best. On this machine the attempts run in worker processes. On AWS, the state machines in `backend/statemachines/` run them in a Map state (checked locally; not deployed yet).

A run that ends `FAILED` because the event cannot be seated says why (`The event cannot be seated without breaking a hard rule: ...`). The solver's time limit never causes that: a run that is out of time keeps the best valid plan it has.

### Errors

Every error has the same shape:

```json
{"error": {"code": "not_found", "message": "There is no event 'nobody'. Create it with POST /events/nobody/seed."}}
```

| HTTP status | `code` | When |
|---|---|---|
| 400 | `invalid_request` | A malformed id, a body that is not a JSON object, a field given twice, an unknown field, or a value out of range. |
| 403 | `forbidden` | Only on the public demo (`access: sessions`, below): seeding without the organiser's IAM credentials, or a solve or RSVP on an event that is not the visitor's own copy. |
| 404 | `not_found` | No such event, plan version, execution or route. |
| 409 | `conflict` | The request needs something that is not there yet, e.g. an RSVP before the first plan. |
| 413 | `payload_too_large` | The body is over 16 KB. |
| 429 | `rate_limited` | Too many requests: wait `Retry-After` seconds. The local dev server answers this. On AWS, API Gateway's throttling answers before the API does, with its own body: `{"message": "Too Many Requests"}`. |
| 500 | `internal_error` | A bug, or a database or workflow error that a retry will not fix. The message never carries the details (no stack traces, file paths or exception text); they are only in the server logs. |
| 503 | `service_unavailable` | DynamoDB or Step Functions was busy or could not be reached: try again after `Retry-After` seconds. For a solve or an RSVP the message says that it is not known whether the run started, so check the latest plan before trying again. |

Every request writes one JSON log line: route, status, duration, ids and error code. Request bodies, names, ages and wheelchair use are never logged.

### Throttling

On AWS, API Gateway allows 1 request a second, in bursts of up to 2, on each route that writes (`POST /sessions`, seed, solve and RSVP), and 20 a second, in bursts of 40, on every other route. These limits are for all callers together. The dev server applies the same numbers to each client, except that polling (`GET /executions/{executionId}`) is never throttled; `--write-limit` and `--read-limit` change them. `sam local` does not throttle. Throttling only limits how fast anyone can call the API: it is not authentication.

### Access: the public demo

`GET /health` says which rules apply in its `access` field (the `DEMO_ACCESS` setting):

| `access` | Where | Rules |
|---|---|---|
| `open` | The dev server, `sam local`, the tests | Any event can be seeded, solved and given late RSVPs. |
| `sessions` | The AWS stack (`backend/template.yaml`) | Each visitor works on their own copy of the sample from `POST /sessions`, under an unguessable id (`session-` and 24 hex digits) that works like a private link. Solves and RSVPs work only on such copies; every other event is read-only (403). Seeding is for the organiser only: API Gateway lets through only requests signed with IAM credentials, and the handler checks again. |

A copy's data expires 7 days after it was written (`expiresAt`): DynamoDB's TTL deletes expired items, usually within a few days of that.

---

## GET /health

Shows that the API is up, which adapters it uses (`store`: `memory` or `dynamodb`; `workflow`: `local` or `aws`) and which access rules apply (`access`: `open` or `sessions`, see above). It reads nothing from storage.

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
  "access": "open",
  "time": "2026-12-19T18:23:54Z"
}
```

## POST /sessions

Makes a new copy of the sample event for one visitor, the same 400 guests, 110 parties and 46 tables that seeding loads, under a new unguessable id, and answers `201`. On the public demo the web app calls it when it opens without a copy of its own, and puts the id in its address (`?event=session-...`), so the visitor can come back to the same copy. The copy's data expires at `expiresAt`, 7 days later. The request takes no body.

<!-- example: session request -->
```http
POST /sessions
```

<!-- example: session response 201 -->
```json
{
  "eventId": "session-3f9c2a7d41e8b06c5d2e9a14",
  "seeded": true,
  "counts": {
    "guests": 400,
    "parties": 110,
    "tables": 46,
    "rules": 1,
    "seatsNeeded": 410,
    "seats": 460
  },
  "expiresAt": "2026-12-26T18:23:54Z"
}
```

The copy is an ordinary event: read it, solve it and send late RSVPs to it with the routes below.

<!-- example: session-event request -->
```http
GET /events/session-3f9c2a7d41e8b06c5d2e9a14/plans/latest
```

<!-- example: session-event response 404 -->
```json
{
  "error": {
    "code": "not_found",
    "message": "No plan has been saved for event 'session-3f9c2a7d41e8b06c5d2e9a14' yet."
  }
}
```

## POST /events/{eventId}/seed

Loads the sample event (400 guests in 110 parties, 46 tables) under `eventId`. This replaces the event's guests, tables and rules, and deletes its plans. `replacedItems` counts what was deleted. The request takes no body. On the public demo (`access: sessions`) only the organiser can seed, with a request signed with IAM credentials; visitors get their own copy from `POST /sessions` instead.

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
    "standing": 0,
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
  "assignments": {"G001": "T02", "G002": "T26", "G003": "T26"},
  "standing": []
}
```

## POST /events/{eventId}/rsvp

Seats a late party in the latest plan, moving as few already-seated guests as possible. Elders and wheelchair users move only if there is no other way. The new guests get the next free ids (here `G401` to `G405`, party `P111`), named `"<party> #1"`, `"<party> #2"` and so on.

| Field | Default | Range | Meaning |
|---|---|---|---|
| `party` | required | 1 to 80 characters | The party's name, without control characters or line breaks. |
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

On the public demo (`access: sessions`), seeding without IAM credentials:

<!-- example: seed-forbidden request access=sessions -->
```http
POST /events/demo/seed
```

<!-- example: seed-forbidden response 403 -->
```json
{
  "error": {
    "code": "forbidden",
    "message": "Only the organiser can load the sample into an event on this demo: it needs their AWS credentials. Start your own copy of the sample with POST /sessions instead."
  }
}
```

and a solve on an event that is not the visitor's own copy:

<!-- example: solve-forbidden request access=sessions -->
```http
POST /events/demo/solve
```

<!-- example: solve-forbidden response 403 -->
```json
{
  "error": {
    "code": "forbidden",
    "message": "Event 'demo' is read-only on this public demo. Start your own copy of the sample with POST /sessions and try it there."
  }
}
```

A 503 when DynamoDB or Step Functions is busy or unreachable carries a `Retry-After` header, for example on a solve:

```json
{
  "error": {
    "code": "service_unavailable",
    "message": "The database or the workflow service is busy or could not be reached, so it is not known whether the solve started. Check the latest plan in a moment before you try again."
  }
}
```

## The page's routes: venue, guests and seat requests

Code: `backend/src/shaadi/desk_api.py`, with the group matching and priority in `desk.py`.

### `POST /weddings`

A new wedding from a drawn venue, kept for 7 days. A floor is 100 units wide and 60 deep; `x` and `y` are an item's centre. `type` is `table`, `food`, `stage`, `dance`, `entrance`, `stairs`, `washroom` or `area`; only a table has `seats`, `shape` (`round` or `long`) and `elders` (kept for guests of 70 or more). Wheelchair users are seated only on floors with `stepFree`. Every organiser route answers with this same board. `eventId` is the organiser's private link; share only `joinCode`.

<!-- example: create-wedding request -->
```http
POST /weddings
Content-Type: application/json

{"name": "Asha and Ravi", "venue": {"floors": [{"name": "Ground floor", "stepFree": true, "items": [{"id": "T1", "type": "table", "x": 20, "y": 20, "w": 9, "h": 9, "label": "", "seats": 2, "shape": "round", "elders": false}]}]}}
```

<!-- example: create-wedding response 201 -->
```json
{
  "eventId": "session-11b4a2fc428784d7729ae38c",
  "name": "Asha and Ravi",
  "joinCode": "5a02ad063e3e7653",
  "endsAt": 1798353143,
  "venue": {
    "floors": [
      {
        "name": "Ground floor",
        "stepFree": true,
        "items": [
          {
            "id": "T1",
            "type": "table",
            "x": 20,
            "y": 20,
            "w": 9,
            "h": 9,
            "label": "",
            "seats": 2,
            "shape": "round",
            "elders": false
          }
        ]
      }
    ]
  },
  "guests": [],
  "assignments": null,
  "seats": {
    "total": 2,
    "used": 0
  },
  "requests": [],
  "standing": [],
  "filled": []
}
```

### `POST /events/{eventId}/guests`

Replaces the guest list. Keep each guest's `id`; leave it out for a new guest. The seating (`assignments`) stays while it still fits, and becomes `null` when it does not.

<!-- example: save-guests request -->
```http
POST /events/session-11b4a2fc428784d7729ae38c/guests
Content-Type: application/json

{"guests": [{"name": "Anil Sharma", "age": 45, "group": "Sharma family", "wheelchair": false}, {"name": "Meena Sharma", "age": 41, "group": "Sharma family", "wheelchair": false}]}
```

<!-- example: save-guests response 200 -->
```json
{
  "eventId": "session-11b4a2fc428784d7729ae38c",
  "name": "Asha and Ravi",
  "joinCode": "5a02ad063e3e7653",
  "endsAt": 1798353143,
  "venue": {
    "floors": [
      {
        "name": "Ground floor",
        "stepFree": true,
        "items": [
          {
            "id": "T1",
            "type": "table",
            "x": 20,
            "y": 20,
            "w": 9,
            "h": 9,
            "label": "",
            "seats": 2,
            "shape": "round",
            "elders": false
          }
        ]
      }
    ]
  },
  "guests": [
    {
      "id": "Gbe03d65d7a",
      "name": "Anil Sharma",
      "age": 45,
      "group": "Sharma family",
      "wheelchair": false
    },
    {
      "id": "G7e8bf95924",
      "name": "Meena Sharma",
      "age": 41,
      "group": "Sharma family",
      "wheelchair": false
    }
  ],
  "assignments": null,
  "seats": {
    "total": 2,
    "used": 0
  },
  "requests": [],
  "standing": [],
  "filled": []
}
```

### `POST /events/{eventId}/venue`

Replaces the venue, with the same rule for the seating. Then seat everyone with `POST /events/{eventId}/solve`, with `"keepGroups": true` so that a group is split only when no table can hold it.

<!-- example: save-venue request -->
```http
POST /events/session-11b4a2fc428784d7729ae38c/venue
Content-Type: application/json

{"venue": {"floors": [{"name": "Ground floor", "stepFree": true, "items": [{"id": "T1", "type": "table", "x": 20, "y": 20, "w": 9, "h": 9, "label": "", "seats": 2, "shape": "round", "elders": false}]}]}}
```

<!-- example: save-venue response 200 -->
```json
{
  "eventId": "session-11b4a2fc428784d7729ae38c",
  "name": "Asha and Ravi",
  "joinCode": "5a02ad063e3e7653",
  "endsAt": 1798353143,
  "venue": {
    "floors": [
      {
        "name": "Ground floor",
        "stepFree": true,
        "items": [
          {
            "id": "T1",
            "type": "table",
            "x": 20,
            "y": 20,
            "w": 9,
            "h": 9,
            "label": "",
            "seats": 2,
            "shape": "round",
            "elders": false
          }
        ]
      }
    ]
  },
  "guests": [
    {
      "id": "Gbe03d65d7a",
      "name": "Anil Sharma",
      "age": 45,
      "group": "Sharma family",
      "wheelchair": false
    },
    {
      "id": "G7e8bf95924",
      "name": "Meena Sharma",
      "age": 41,
      "group": "Sharma family",
      "wheelchair": false
    }
  ],
  "assignments": null,
  "seats": {
    "total": 2,
    "used": 0
  },
  "requests": [],
  "standing": [],
  "filled": []
}
```

### `GET /join/{code}`

The public page. An unknown or expired code gets a 404.

<!-- example: join request -->
```http
GET /join/5a02ad063e3e7653
```

<!-- example: join response 200 -->
```json
{
  "name": "Asha and Ravi"
}
```

### `POST /join/{code}`

Ask for a seat. `name`, `age` and an `email` or `phone` are required. `group` is whoever they came with, a group or a guest. At most 100 requests per wedding.

<!-- example: request-seat request -->
```http
POST /join/5a02ad063e3e7653
Content-Type: application/json

{"name": "Kamla Sharma", "age": 74, "group": "Sharma", "wheelchair": false, "email": "kamla@example.com", "phone": "98765 43210"}
```

<!-- example: request-seat response 201 -->
```json
{
  "requestId": "adc9dfd2466e4404",
  "status": "waiting"
}
```

### `GET /join/{code}/{requestId}`

`status` is `waiting`, `seated` (then `table` and `floor` are set) or `confirmed` (on the guest list, while the hosts rearrange the seating).

<!-- example: request-status request -->
```http
GET /join/5a02ad063e3e7653/adc9dfd2466e4404
```

<!-- example: request-status response 200 -->
```json
{
  "name": "Kamla Sharma",
  "status": "waiting",
  "table": null,
  "floor": null
}
```

### `GET /events/{eventId}/board`

Everything the organiser's page shows. `requests` lists the people waiting, first in line first: points are the age, +30 for a wheelchair user, +25 when someone from their group is seated; ties go to whoever asked first. `groupFound` says whether the group they typed was recognised.

<!-- example: board request -->
```http
GET /events/session-11b4a2fc428784d7729ae38c/board
```

<!-- example: board response 200 -->
```json
{
  "eventId": "session-11b4a2fc428784d7729ae38c",
  "name": "Asha and Ravi",
  "joinCode": "5a02ad063e3e7653",
  "endsAt": 1798353143,
  "venue": {
    "floors": [
      {
        "name": "Ground floor",
        "stepFree": true,
        "items": [
          {
            "id": "T1",
            "type": "table",
            "x": 20,
            "y": 20,
            "w": 9,
            "h": 9,
            "label": "",
            "seats": 2,
            "shape": "round",
            "elders": false
          }
        ]
      }
    ]
  },
  "guests": [
    {
      "id": "Gbe03d65d7a",
      "name": "Anil Sharma",
      "age": 45,
      "group": "Sharma family",
      "wheelchair": false
    },
    {
      "id": "G7e8bf95924",
      "name": "Meena Sharma",
      "age": 41,
      "group": "Sharma family",
      "wheelchair": false
    }
  ],
  "assignments": null,
  "seats": {
    "total": 2,
    "used": 0
  },
  "requests": [
    {
      "id": "adc9dfd2466e4404",
      "name": "Kamla Sharma",
      "age": 74,
      "wheelchair": false,
      "group": "Sharma",
      "groupFound": true,
      "email": "kamla@example.com",
      "phone": "919876543210",
      "createdAt": "2026-12-20T06:32:23Z",
      "status": "waiting",
      "tableId": null,
      "points": 74,
      "why": [
        "Age 74"
      ],
      "notice": null,
      "message": null
    }
  ],
  "standing": [],
  "filled": []
}
```

### `POST /events/{eventId}/requests/{requestId}`

`seat` gives the person the best free seat (beside their group if possible) and tells them; `notify` tells them again (3 emails at most); `remove` takes them off the list. `notice.status` is `sent`, `failed`, `no_email` (they gave only a phone number) or `off` (no `MAIL_FROM`). A seat stays given even if the email fails. Before the seating is arranged, or with no seat that fits:

<!-- example: seat-too-early request -->
```http
POST /events/session-11b4a2fc428784d7729ae38c/requests/adc9dfd2466e4404
Content-Type: application/json

{"action": "seat"}
```

<!-- example: seat-too-early response 409 -->
```json
{
  "error": {
    "code": "conflict",
    "message": "Arrange the seating first. Then free seats can be given out."
  }
}
```

### `POST /events/{eventId}/seats/free`

The guest is not coming: they leave the list, and their seat goes to the first person in line who fits it, who is told. For that one seat, the group points count only for a group sitting at that table. `filled` in the answer lists who got it (`name`, `tableId`, `why`, `notice`). A guest without a seat gets a 404:

<!-- example: free-seat-missing request -->
```http
POST /events/session-11b4a2fc428784d7729ae38c/seats/free
Content-Type: application/json

{"guestId": "G0"}
```

<!-- example: free-seat-missing response 404 -->
```json
{
  "error": {
    "code": "not_found",
    "message": "That guest has no seat."
  }
}
```
