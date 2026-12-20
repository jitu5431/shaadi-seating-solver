# Shaadi Seating Solver

[![CI](https://github.com/jishu123456789/shaadi-seating-solver/actions/workflows/ci.yml/badge.svg)](https://github.com/jishu123456789/shaadi-seating-solver/actions/workflows/ci.yml)

Draw your wedding venue, seat every family together, and give free seats to the people waiting.

Built for **AWS Winter Hacks** (17 to 20 December 2026).

![Guests seated with their families on a venue the hosts drew](docs/screenshots/app/seating.png)

## What it does

1. **Venue.** Draw your own plan: any number of floors up to six, round and long tables, eating areas, a stage, a dance floor, stairs. Drag to draw, move and resize.
2. **Guests.** Name, age, the group they came with, and whether they use a wheelchair. Type them in or paste a list.
3. **Seating.** One button seats everyone. Groups stay at one table, wheelchair users go only to floors they can reach, and elders get the tables kept for them.
4. **Requests.** Share a link. People ask for a seat, and the hosts see them in priority order. When a guest does not come, the seat goes to the first person in line who fits it, and they are told by email. WhatsApp is one tap: it opens a chat with the message written.

**Who comes first** (`backend/src/shaadi/desk.py`): the person's age in points, +30 for a wheelchair user, +25 when someone from their group is already seated (for a freed seat: at that very table). Ties go to whoever asked first. "Who did you come with?" is matched to a group or a guest by name; an unclear answer is never guessed.

**Limits.** WhatsApp messages are not sent automatically: that needs a WhatsApp Business account. Emails need an address verified in Amazon SES, and a new AWS account can only email verified addresses until AWS lifts the SES sandbox. A wedding is kept for 7 days. Whoever has the hosts' page address can edit the plan; there are no accounts.

The solver underneath was first built for a fixed 400-guest hall. The sections below describe that solver, its sample and its measured results; the API for it still works.

## The problem

Seating a big Indian wedding is a puzzle with hard rules and soft wishes. In the sample event, 400 guests in 110 families sit at 46 tables in a cold hall:

- **Hard rules.** Everyone gets a seat, and no table is over capacity. The 10 wheelchair users sit at one of the 5 step-free tables (a wheelchair takes 2 seats). No one aged 70 or over sits at the 8 draughty tables by the entrance. Uncle Rakesh and Uncle Mahesh sit apart.
- **Wishes.** Elders at the 6 warm tables, families together, tables evenly filled. Warm seats are deliberately scarce: the elders' families need 69 and there are 60.
- **The twist.** Dinner is about to start when another family says yes. They must be seated without reshuffling the whole hall.

## Screenshots

| Draw the venue | Seat requests, first in line first |
|---|---|
| ![The venue editor](docs/screenshots/app/venue.png) | ![The request list](docs/screenshots/app/requests.png) |

## Architecture

The design on AWS, as the template defines it. It is not deployed yet; what runs today is described below the diagram.

```mermaid
flowchart LR
  page["React page<br/>AWS Amplify Hosting"] --> api["Amazon API Gateway<br/>HTTP API"]
  api --> fns["AWS Lambda<br/>Python 3.12, arm64"]
  fns --> db[("Amazon DynamoDB<br/>on-demand")]
  fns --> sfn["AWS Step Functions"]
  subgraph sfn_steps [solve and RSVP workflows]
    v[ValidateAndPrepare] --> m["Map state:<br/>solver attempts in parallel"] --> b[SelectBest] --> s[SavePlan]
  end
  sfn --> v
  m --> db
  s --> db
```

Today the same Lambda handlers run in `sam local start-api` against DynamoDB Local. sam local cannot run state machines, so there the API function runs the four workflow steps itself, in the same order, with the attempts as parallel processes. The local diagram, the routes and the data model are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## AWS tools and services

| Tool or service | Its job in this project | How it is used today |
|---|---|---|
| **AWS SAM** | Infrastructure as code: `backend/template.yaml` defines 13 functions, 5 tables, the HTTP API, 2 state machines and a log group, in `ap-south-1`. | Used: `sam validate --lint` passes in CI on every push, `sam build` passes, and `sam deploy` deployed the stack on 20 December 2026 (`scripts/deploy_aws.sh`). |
| **AWS SAM CLI, `sam local start-api`** | Runs the API from the template on this computer. | Used: serves the 9 routes and runs the real Lambda handlers in the Lambda Python 3.12 arm64 image (Docker). The demo and its three recorded runs go through it. |
| **DynamoDB Local** (AWS's image) | Local stand-in for DynamoDB. | Used: holds the guests, tables, rules, plan versions and run records in the local demo. The store's contract tests also pass against it. |
| **AWS Step Functions Local** (AWS's image) | Local stand-in for Step Functions. | Used once, optionally: it ran the solve state machine with mocked Lambda responses, including its failure path. No Lambda code ran inside it. |
| **AWS Lambda** (Python 3.12, arm64) | 9 functions behind the API routes, and 4 workflow steps (the attempt function has 1,792 MB). | Pending until deployed. Locally, the same handlers run in sam local. |
| **Amazon API Gateway** (HTTP API) | 9 routes, CORS for the page's origin only, throttling per route, and an IAM-only seed route. | Pending until deployed. Locally, sam local serves the routes; it does not emulate the IAM authorizer or the throttling. |
| **AWS Step Functions** | Two Standard workflows, solve and late-RSVP repair. A Map state runs up to 8 seeded solver attempts in parallel, and the best wins. | Pending until deployed. The definitions are validated offline: asl-validator, `sam validate --lint`, and a test that runs both, state by state, with the real step handlers. |
| **Amazon DynamoDB** (on-demand) | Guests, tables, rules, every plan version, and each run's attempts. Temporary data expires after 7 days. | Pending until deployed. Locally: DynamoDB Local, and moto in the tests. |
| **Amazon CloudWatch Logs** | One log group, kept 7 days: one JSON line per request and workflow step, with no guest data. | Pending until deployed. Locally, the same JSON lines appear in the sam local terminal. |
| **AWS Amplify Hosting** | Hosts the page, built from this repository with `amplify.yml`. | Pending until deployed. Locally, Vite serves the page; the production build passes. |
| **AWS IAM** | A role per function with only the access it needs; a deployer policy ([docs/iam/shaadi-deployer-policy.json](docs/iam/shaadi-deployer-policy.json)); signed requests for seeding. | Pending until deployed. The policy is written; the account is not set up yet. |

## How it works

[![Shaadi Seating Solver optimisation pipeline for planning and on-the-day seat assignments](docs/images/optimisation-architecture.webp)](docs/images/optimisation-architecture.webp)

### The solver

1. **Greedy start.** Families are seated in order of difficulty: those with the fewest legal tables first. Families with a wheelchair user come first, since they need one of the 5 step-free tables. Then families with an elder, who must not sit in the draught. Then everyone else, larger families first. Each whole family goes to the table where it adds the least cost, and accessible seats are kept for the people who need them. A family is split only if no table can hold it.
2. **Simulated annealing.** From that plan, the solver tries hundreds of thousands of small changes: move a guest, swap two guests, move a whole family, or exchange one family for others at another table. A change that would break a hard rule is never made. A better plan is always accepted. A slightly worse one is sometimes accepted, less often as the search cools, so it can climb out of dead ends. The best valid plan seen is the result.
3. **Delta scoring.** Each change is scored only by what it changes at the few tables it touches, never by re-scoring the whole hall. That is what makes so many tries cheap: on this computer, a 5-second budget (1.25 million planned changes) finishes in about a second.
4. **Parallel attempts.** A solve runs 4 independent attempts with different seeds at the same time and keeps the best. The same input always gives the same plan. On AWS the Step Functions Map state runs them as parallel Lambda invocations (all four start in the same millisecond); locally they run as parallel processes.
5. **An independent check.** A separate validator, which shares nothing with the search's bookkeeping, checks every final plan. An invalid plan is never saved.

The score is the sum of three penalties: elders not at warm tables, families split across tables, and uneven table loads.

### The late RSVP

1. **Keep the family together, with a move cap.** It first tries to seat the late family at one table, else at two neighbouring tables, while moving at most 6 already-seated guests.
2. **Make room by moving whole families.** Only whole families with no elder and no wheelchair user, sitting together at one table, may move, each to the free seats where it costs least, smallest first. No existing family is split to make room.
3. **Chain moves.** When no table has free seats for such a family, smaller families first leave a table for free seats elsewhere, then it takes their place. Every guest in a chain counts towards the 6.
4. **Fallbacks.** If the family cannot be kept together within 6 moves: direct insertion (nobody moves), then local repair around 3, 6 and then 12 tables, then a wider re-optimisation. In these, the search adds 8 points for each seated guest it moves, so it prefers few moves.
5. **Protected guests and a safe failure.** Elders and wheelchair users are not moved unless there is no other way. If nothing works, the previous plan stays and the organiser is told why.

There is no optimisation library or external solver: the backend uses only Python's standard library (and boto3, which Lambda provides).

## Results, measured locally

From three recorded runs of the whole demo against sam local and DynamoDB Local, with identical plans each time ([docs/DEMO_RESULTS.md](docs/DEMO_RESULTS.md)). Nothing here was measured on AWS.

| | Result |
|---|---|
| Guests seated | 400 of 400, 0 hard violations (also checked independently of the solver) |
| Elders at warm tables | 18 of 20, including all 4 wheelchair-using elders; none in the draught |
| Wheelchair users at accessible tables | 10 of 10 |
| Families kept together | 110 of 110 |
| Total soft penalty | **104**, the same as the organiser's independent exact check of this sample (gap 0) |
| Late RSVP: the Sharma family, 5 guests | Seated at two neighbouring tables; **3 guests moved, 397 unchanged: 99.25% of the seating preserved**; no elder or wheelchair user moved |
| Impossible request: 16 more wheelchair users | Refused with the reason (54 accessible seats needed, 50 exist); nothing saved |
| From the click to the plan on screen | 2.3 s warm, 3.8 s on a cold start |

The 104 benchmark applies only to this sample and its scoring. The solver is a heuristic: it is not guaranteed to find the best possible plan.

## Run it locally

You need Docker Desktop, the AWS SAM CLI, Python 3.12 and Node.js 22.12 or later. Nothing here calls AWS: every credential is a dummy. Set up once, from the repository root:

```sh
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && cd ..
cd frontend && npm ci && npx playwright install chromium && cd ..
```

Then, from the repository root (these are the commands of [docs/DEMO_CHECKLIST.md](docs/DEMO_CHECKLIST.md), Path A):

1. Start DynamoDB Local fresh and create the tables:

   ```sh
   docker compose -f docker-compose.local.yml down
   scripts/local_aws_up.sh
   ```

2. Start the SAM CLI's local API in its own terminal, and leave it running. Wait for `Running on http://127.0.0.1:3000`. A warning that the `AWS_IAM` authorizer is not supported locally is expected.

   ```sh
   scripts/sam_local_api.sh
   ```

3. Optional: rehearse the whole demo automatically. It resets the demo event, drives the page in a browser and checks DynamoDB Local. It needs port 5173 free, so run it before step 4.

   ```sh
   scripts/demo_run.sh rehearsal
   rm docs/demo-runs/rehearsal.json
   ```

4. Start the page in a second terminal, pointed at the local API, and leave it running:

   ```sh
   cd frontend
   VITE_API_URL=http://127.0.0.1:3000 npm run dev -- --host localhost --port 5173 --strictPort
   ```

5. Reset the demo event to the untouched sample. It works on DynamoDB Local only, never deletes tables, leaves other events alone, and has `--dry-run`.

   ```sh
   backend/.venv/bin/python scripts/reset_demo.py --endpoint-url http://127.0.0.1:8000
   ```

6. Check the API and the data:

   ```sh
   curl -s http://127.0.0.1:3000/health
   curl -s http://127.0.0.1:3000/events/demo | backend/.venv/bin/python -c 'import json,sys; print(json.load(sys.stdin)["counts"])'
   curl -s -o /dev/null -w 'latest plan: HTTP %{http_code}\n' http://127.0.0.1:3000/events/demo/plans/latest
   backend/.venv/bin/python scripts/show_local_tables.py demo
   ```

   Expect `"store": "dynamodb"` and `"workflow": "local"`; 400 guests, 110 parties, 46 tables and 1 rule; and `HTTP 404`, because there is no plan yet.

7. Open **http://localhost:5173/?event=demo**. Use `localhost`, not `127.0.0.1`: sam local's CORS answer allows only `http://localhost:5173`.

To stop: Ctrl+C in the page's terminal and in sam local's (it removes its own containers), then `docker compose -f docker-compose.local.yml down`.

**Quicker, without Docker:** the in-memory dev server runs the same API handlers with an in-memory store: `backend/.venv/bin/python scripts/dev_server.py --seed demo`, then `cd frontend && npm run dev`, and open http://localhost:5173.

## Run the tests

One command runs every check, as CI does on every push:

```sh
scripts/test_all.sh
```

The latest run passed all five steps: 174 backend unit tests (97.19% coverage of the solver, repair, scoring and validation), 337 integration tests (97.74% of the whole backend; both gates require 85%), the template and state machine validation with no findings, 148 frontend tests and the production build, and 10 end-to-end tests in Chromium.

The HTTP tests need a running API. Against sam local (steps 1 and 2 above):

```sh
cd backend && SHAADI_API_URL=http://127.0.0.1:3000 .venv/bin/python -m pytest tests/test_e2e_http.py -v
```

Details, edge cases and the regression tests: [docs/testing.md](docs/testing.md).

## Deploy your own copy on AWS

One script deploys everything to **your own** AWS account: the backend stack (API Gateway, Lambda, Step Functions, DynamoDB) and the web page (Amplify Hosting), with the API locked to the page's address. Each person uses their own AWS account and their own access key. Never share your key file, and never commit it: this repository ignores every `.csv`.

### 1. Install the tools (once)

macOS with Homebrew:

```sh
brew install awscli aws-sam-cli python@3.12 node zip
```

Node.js must be 22.12 or later (`node --version`). On Linux, install the AWS CLI v2, the AWS SAM CLI, Python 3.12 and Node.js 22 from their websites. On Windows, in PowerShell:

```powershell
winget install Amazon.AWSCLI Amazon.SAM-CLI Python.Python.3.12 OpenJS.NodeJS.LTS
```

Then open a new **Git Bash** window for the commands below.

### 2. Create an access key in your AWS account (once, about 5 minutes)

1. Sign in to the [AWS console](https://console.aws.amazon.com) as the account owner. Turn on MFA for the root user if it is off (account name, top right, then **Security credentials**).
2. Open **IAM**, then **Users**, then **Create user**. Name it `shaadi-deployer`, and leave console access unticked. Choose **Attach policies directly**, tick **AdministratorAccess**, and create the user. (For a tighter policy, use [docs/iam/shaadi-deployer-policy.json](docs/iam/shaadi-deployer-policy.json) with your account ID in place of `ACCOUNT_ID`.)
3. Open the user, then **Security credentials**, then **Create access key**. Choose **Command Line Interface (CLI)**, confirm, and create it. Click **Download .csv file**. The secret is shown only once.
4. Recommended: in **Billing and Cost Management**, then **Budgets**, create a monthly cost budget of $5 with an email alert. In **Service Quotas**, then **AWS Lambda**, check **Concurrent executions** in Asia Pacific (Mumbai). If it says 10, request 1000. The page works with 10, but the API's maximum of 8 parallel attempts needs more.

### 3. Deploy

```sh
git clone https://github.com/jishu123456789/shaadi-seating-solver.git
cd shaadi-seating-solver
scripts/deploy_aws.sh ~/Downloads/shaadi-deployer_accessKeys.csv
```

The script stores the key in `~/.aws/credentials` as the profile `shaadi` (it never prints it; you can delete the `.csv` afterwards), then builds and deploys the backend, builds the page and uploads it to Amplify. The first run takes about 5 minutes. At the end it prints the page's address, `https://main.<app-id>.amplifyapp.com`. Open it and create a venue.

After changing the code, run `scripts/deploy_aws.sh` again, without the `.csv`, to update both the backend and the page.

To email people their seat, verify your address in the AWS console (**Amazon SES**, **Identities**, **Create identity**, in the same region), then deploy with it:

```sh
MAIL_FROM=you@example.com scripts/deploy_aws.sh
```

A new account is in the SES sandbox: verify the addresses you test with too, or ask for production access under **Account dashboard**.

Settings, as environment variables: `REGION` (default `ap-south-1`), `PROFILE` (default `shaadi`), `STACK` and `APP_NAME` (both default `shaadi-seating-solver`). The table names are fixed, so one account and region hold one copy.

### 4. Remove it

```sh
scripts/destroy_aws.sh
```

It asks first, then deletes the stack (the tables and their data included) and the Amplify app. Afterwards, delete the access key in IAM if you no longer need it.

### Cost

Nothing runs while nobody uses the page: Lambda, API Gateway, Step Functions and on-demand DynamoDB charge per request, and the stored data and logs are tiny (logs are kept 7 days, demo copies expire after 7 days). Measured use on 20 December 2026: a visitor who starts a copy, solves and adds a late RSVP costs about a fifth of a US cent, mostly DynamoDB writes and Step Functions transitions, and most of it is inside the AWS Free Tier for a new account. Throttling (1 new copy, solve or RSVP a second per route) caps abuse, but it is not a spending limit: the budget alert is what tells you.

The full checklist behind the script, with a check for every step, is [docs/AWS_HANDOFF.md](docs/AWS_HANDOFF.md).

## Limitations

- **Not deployed or measured on AWS yet.** Every figure above is local. On AWS these are untested so far: the Map state's parallel Lambda attempts, the IAM authorizer, CORS, throttling and the real run times.
- **A heuristic.** It matched the benchmark on the sample, but gives no optimality guarantee, and the benchmark exists only for the sample.
- **One venue model.** All tables have the same capacity, and a wheelchair counts as 2 seats (a setting in `backend/src/shaadi/models.py`).
- **The built-in sample only.** There is no import of your own guest list yet, and no sign-in.
- **No relaxed mode.** Elders never sit in the draught. If no valid plan exists, the app explains why instead.
- **The late-RSVP move cap.** The family is kept together only if that moves at most 6 seated guests; otherwise it may be split across tables.

## AI tools used

- **Claude Code** (Claude Opus 5.5) wrote part of the code.
- **The Claude chat app** (claude.ai) helped choose the project and plan the steps.

## Credits

Every dependency with its licence, and the fonts and icons: [docs/CREDITS.md](docs/CREDITS.md). The UI was written fresh for this project, and no code was copied from other projects. The guest names in the sample are random combinations of common first names and surnames; no real person is described.

## Repository

| Path | What |
|---|---|
| `backend/src/shaadi/` | Solver, late-RSVP repair, scoring, validation, API handlers, stores, workflow steps |
| `backend/template.yaml`, `backend/statemachines/` | The AWS SAM template and the two state machines |
| `frontend/` | The React page |
| `scripts/` | Test runner, local AWS tools, demo reset and demo runs |
| `data/sample_event.json` | The synthetic sample: 400 made-up guests, generated by `scripts/generate_sample_event.py` with seed 2026 |
| `docs/` | Architecture, API reference, testing, AWS handoff, demo checklist, script and results, credits, submission |
| `WRITEUP.local.md`, `WRITEUP.aws.md` | The hackathon writeup: as true today, and the version for after the deployment |

## Licence

MIT. See [LICENSE](LICENSE).
