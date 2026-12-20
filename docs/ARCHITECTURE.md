# Architecture

**Status:** the system runs end to end on this computer with the AWS SAM CLI and DynamoDB Local. AWS deployment: pending. Anything below that only AWS can run (API Gateway, Step Functions, Amplify Hosting) is defined in `backend/template.yaml` and `amplify.yml` and checked offline. It is not yet tested on AWS; the checks to run there are in [AWS_HANDOFF.md](AWS_HANDOFF.md).

## The system on AWS (as defined in the template)

```mermaid
flowchart LR
  subgraph sfn ["AWS Step Functions: shaadi-solve and shaadi-repair"]
    direction LR
    prep["ValidateAndPrepare"] --> map["SolveAttempts<br/>Map state, up to 8 at once"] --> best["SelectBest"] --> save["SavePlan"]
  end
  user(["Organiser's browser"]) --> page["React page<br/>AWS Amplify Hosting"]
  page -- "HTTPS, JSON" --> api["Amazon API Gateway<br/>HTTP API: 9 routes,<br/>CORS, throttling"]
  api --> fns["AWS Lambda, Python 3.12, arm64<br/>9 API functions"]
  fns -- "guests, tables, rules,<br/>plan versions" --> db[("Amazon DynamoDB<br/>5 tables, on-demand")]
  fns -- "StartExecution,<br/>DescribeExecution" --> prep
  map -- "RunAttempt:<br/>one seeded attempt each" --> att["Lambda<br/>shaadi-step-attempt<br/>1,792 MB"]
  att -- "full plan" --> db
  save -- "checked plan,<br/>new version" --> db
  fns -. "JSON log lines" .-> logs["Amazon CloudWatch Logs<br/>7 days"]
```

Infrastructure as code: AWS SAM, one stack `shaadi-seating-solver` in `ap-south-1` (Mumbai). An offline `sam build` (SAM CLI 1.175.0) builds 13 functions: 9 behind API routes and 4 workflow steps. The page's build settings are in `amplify.yml`.

## The same system on this computer (what runs today)

```mermaid
flowchart LR
  browser(["Browser at<br/>http://localhost:5173"]) --> vite["Vite dev server<br/>the same React page"]
  vite -- "VITE_API_URL" --> sam["AWS SAM CLI<br/>sam local start-api<br/>port 3000"]
  sam --> lambda["The real Lambda handlers<br/>in the Lambda Python 3.12<br/>arm64 image (Docker)"]
  lambda --> ddb[("DynamoDB Local 3.3.2<br/>(Docker), port 8000")]
  lambda -- "WORKFLOW_BACKEND=local:<br/>the same four steps,<br/>attempts in parallel processes" --> ddb
```

- **sam local does not run state machines.** `backend/env.local.json` sets `WORKFLOW_BACKEND=local`, so the API function runs ValidateAndPrepare, the attempts, SelectBest and SavePlan itself, in the same order, with the attempts as parallel processes (`local_runner.py`). On AWS the same function starts the state machine instead (`sfn_runner.py`).
- **The state machines are checked offline**, not run on AWS. asl-validator and `sam validate --lint` pass on both definitions. A test runs both definitions state by state with the real step handlers on the 400-guest sample (`backend/tests/test_state_machines.py`). The solve state machine ran in AWS Step Functions Local with mocked Lambda responses (`scripts/stepfunctions_local.py`). There, no Lambda code ran, so the Map state's parallelism was not shown.
- **sam local does not emulate the `AWS_IAM` authorizer**, so locally the seed route is open (`DEMO_ACCESS=open`).

## Components

| Part | Where | What it does |
|---|---|---|
| Page | `frontend/` (React 19, TypeScript, Vite) | Event summary, hall map, floor plan, guest search, family highlight, plan quality, late RSVP and the before-and-after comparison. Calls the API with `fetch`; retries only GETs. |
| API handlers | `backend/src/shaadi/api.py` | One handler per route. They validate input, check access (`DEMO_ACCESS`) and answer errors in one JSON shape. One JSON log line per request (`logs.py`). |
| Workflow steps | `workflow.py`, `step_handlers.py` | ValidateAndPrepare, RunAttempt, SelectBest and SavePlan, as plain functions. Step Functions runs them on AWS; `local_runner.py` runs them in sam local and the dev server. |
| Solver | `solver.py`, `evaluate.py`, `validation.py` | Greedy construction, then simulated annealing with delta scoring. A separate validator checks every final plan. |
| Late RSVP repair | `repair.py` | Seats a late party while moving as few seated guests as possible. |
| Stores | `dynamo_store.py`, `memory_store.py` | The same store contract on DynamoDB (and DynamoDB Local) and in memory (the dev server and unit tests). |
| Infrastructure | `backend/template.yaml`, `backend/statemachines/*.asl.json`, `amplify.yml` | Every AWS resource, its permissions, CORS and throttling. |

## Routes

| Route | Lambda function | Notes |
|---|---|---|
| `GET /health` | `shaadi-health` | Reads nothing; reports the store and workflow adapters. |
| `POST /sessions` | `shaadi-create-session` | A visitor's own copy of the sample, id `session-` and 24 hex digits, expiring after 7 days. |
| `POST /events/{eventId}/seed` | `shaadi-seed-event` | Loads the sample. On AWS: `AWS_IAM` authorizer, checked again in the handler. |
| `GET /events/{eventId}` | `shaadi-get-event` | Guests, tables, rules and counts. |
| `GET /events/{eventId}/plans/latest` | `shaadi-get-latest-plan` | The newest plan version. |
| `POST /events/{eventId}/solve` | `shaadi-start-solve` | Starts `shaadi-solve`; answers 202 with the execution to poll. |
| `POST /events/{eventId}/rsvp` | `shaadi-start-rsvp` | Starts `shaadi-repair`; answers 202. |
| `GET /executions/{executionId}` | `shaadi-get-execution` | RUNNING, SUCCEEDED (with the result) or FAILED (with a readable reason). |
| `GET /events/{eventId}/diff` | `shaadi-get-diff` | Guests added, moved and removed between two plan versions. |

Throttling: 20 requests a second (bursts of 40) per route. Seed, sessions, solve and RSVP each allow 1 a second (bursts of 2). CORS allows one exact origin, the `AllowedOrigin` parameter. The full reference, with examples that run as tests, is [api.md](api.md).

## Workflows

Both state machines (`shaadi-solve`, `shaadi-repair`) are Standard workflows with the same four steps, each a Lambda function:

1. **ValidateAndPrepare** loads the event (for an RSVP, also the latest plan and the late party, given new ids), checks it, and plans the attempts: attempt *i* uses seed + *i*.
2. **SolveAttempts**, a Map state with `MaxConcurrency` 8, runs **RunAttempt** once per attempt. Each attempt writes its full plan to `shaadi-attempts` and returns only `{attemptId, score, metrics}`, because Step Functions passes at most 256 KB between states.
3. **SelectBest** picks the winner. For a solve: the lowest total penalty, then the tie-breakers in `DESIGN.md`. For an RSVP: the fewest protected guests moved, then the late party kept together, then the fewest guests moved, then the penalty.
4. **SavePlan** checks the winning plan with the independent validator and saves it as the next plan version. An invalid plan is never saved. If no attempt found a plan, the run fails with the reason and the previous plan stays.

Lambda service errors are retried. Any other error ends in the Fail state `WorkflowFailed`, which keeps the step's readable message. Each run stops after 900 s. The attempt function has 1,792 MB and a 120 s timeout; the API functions have 256 MB and 29 s. A solve asks for 4 attempts of 5 s, and an RSVP for 2 of 3 s. The API accepts 1 to 8 attempts of 0 to 60 s.

## Data model

### Domain (`backend/src/shaadi/models.py`, `data/sample_event.json`)

The JSON form, as in the sample file:

- **Event:** `guests`, `tables` and `rules`, stored under an event id (`demo`, or a visitor's `session-...`).
- **Guest:** `id`, `name`, `party_id`, `age`, `is_elder` (derived from the age), `uses_wheelchair`. An elder is a guest aged 70 or more; `elder_priority = 1 + (age - 70) // 5`. A wheelchair user takes 2 seat-equivalents (`WHEELCHAIR_SEATS`).
- **Table:** `id`, `capacity` (seat-equivalents), `zone` (`warm`, `normal` or `draughty`), `accessible`, and `x`, `y` in the hall.
- **Rule:** `type` (`apart`), `guest_ids`.
- **Plan:** `assignments` (guest id to table id), `status`, `score` (the total soft penalty), `metrics` (hard violations, elders warm, families split, occupancy and the three penalty terms) and `reasons` (why, when no valid plan exists).

### DynamoDB tables

All five are on-demand (`PAY_PER_REQUEST`), with TTL on `expiresAt`.

| Table | Partition key | Sort key | Item |
|---|---|---|---|
| `shaadi-guests` | `eventId` (S) | `guestId` (S) | `position`, `name`, `partyId`, `age`, `isElder`, `usesWheelchair` |
| `shaadi-tables` | `eventId` (S) | `tableId` (S) | `position`, `capacity`, `zone`, `accessible`, `x`, `y` |
| `shaadi-rules` | `eventId` (S) | `ruleId` (S) | `position`, `type`, `guestIds` |
| `shaadi-plans` | `eventId` (S) | `version` (N) | `kind` (`solve` or `rsvp`), `createdAt`, `executionId`, `parentVersion`, `stage`, `attempt`, `party`, `diff`, `status`, `score`, `metrics`, `reasons`, `assignments` |
| `shaadi-attempts` | `executionId` (S) | `attemptId` (S) | `attempt-000`, `attempt-001`, ...: one solver attempt (`attempt`, `seed`, `status`, `score`, `metrics`, `reasons`, `assignments`; for an RSVP also `stage`, `diff`). `execution`: the run record in local mode. Every item has `expiresAt` (7 days). |

- **`position`** keeps each list in its original order, so an event read back is exactly the event stored. The solver's results depend on that order.
- **Plan versions** are never overwritten. Each solve or RSVP saves version *n* + 1, written with a condition (that version must not exist yet). A late RSVP's plan and its new guests are saved in one transaction, which carries a `ClientRequestToken`. A retried save by the same execution succeeds without saving twice.
- **The execution record** (`executionId`, `eventId`, `kind`, `status`, `startedAt`, `finishedAt`, `input`, `result`, `error`) is stored as the `execution` item in local mode. On AWS, Step Functions keeps the execution, and `GET /executions/{id}` reads it from there.
- **Expiry.** A visitor's copy (`session-...`) carries `expiresAt` on every item, so it disappears after 7 days, as do attempts and execution records. Other events never expire.
- **Sizes.** A plan record for the 400-guest sample is about 7.5 KB, far below DynamoDB's 400 KB item limit.

## Access modes

| Setting | Where | Effect |
|---|---|---|
| `DEMO_ACCESS=sessions` | The template (AWS) | Visitors solve and RSVP only on their own `session-...` copies; other events answer 403. Seeding needs an IAM-signed request. |
| `DEMO_ACCESS=open` | `backend/env.local.json`, the dev server, the tests | Every route is open, on this computer only. |
| `WORKFLOW_BACKEND=aws` | The template | The API functions start the state machines. |
| `WORKFLOW_BACKEND=local` | `backend/env.local.json`, the dev server | The API function runs the four steps itself. |

## Logs

One JSON line per request and per workflow step, with only the fields allowed in `backend/src/shaadi/logs.py`. No guest names, ages or mobility; no request bodies, headers, credentials or invitation links; nothing from inside the optimisation loops. On AWS the functions write to the log group `/shaadi-seating-solver/functions`, kept for 7 days.
