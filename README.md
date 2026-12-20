# Shaadi Seating Solver

[![CI](https://github.com/jitu5431/shaadi-seating-solver/actions/workflows/ci.yml/badge.svg)](https://github.com/jitu5431/shaadi-seating-solver/actions/workflows/ci.yml)

Seats 400 guests at a winter wedding: grandparents away from the draught, room for wheelchairs, two feuding uncles at separate tables, and families kept together. When a family RSVPs at the last minute, it re-plans while moving as few already-seated guests as possible.

Built for **AWS Winter Hacks** (17 to 20 December 2026).

![The late RSVP's result: 99.25% of the seating preserved](docs/screenshots/frontend/07-seating-preservation.png)

## The problem

Seating a big Indian wedding is a puzzle with hard rules and soft wishes. In the sample event, 400 guests in 110 families sit at 46 tables in a cold hall:

- **Hard rules.** Everyone gets a seat; no table is over capacity; the 10 wheelchair users sit at one of the 5 step-free tables (a wheelchair takes 2 seats); no one aged 70 or over sits at the 8 draughty tables by the entrance; Uncle Rakesh and Uncle Mahesh sit apart.
- **Wishes.** Elders at the 6 warm tables, families together, tables evenly filled. Warm seats are deliberately scarce: the elders' families need 69 and there are 60.
- **The twist.** Dinner is about to start when another family says yes. They must be seated without reshuffling the whole hall.

## What it does

- **Generates a seating plan** in about a second of solving: a greedy pass seats the hardest guests first, then simulated annealing improves the plan with incremental scoring. Four seeded attempts run in parallel and the best one wins. Hard rules are enforced during the search, and an independent validator checks every plan before it is saved.
- **Seats a late RSVP** with as few moves as possible: it never moves elders or wheelchair users unless there is no other way, tries to keep the late family at one table or two neighbouring ones, makes room by moving only whole parties without elders or wheelchair users, and compares the old and new plans guest by guest.
- **Explains itself.** An interactive floor plan with search, family highlighting and a to-scale hall map; the reason for every hard rule; a before-and-after view of the late RSVP; a plain reason when a request is impossible, with the previous plan kept.
- **Keeps every version.** Each solve or RSVP saves a new plan version; nothing is overwritten.

## Results (measured locally, not yet on AWS)

Three recorded runs of the full demo against the AWS SAM CLI's local API and DynamoDB Local all passed every step, with identical plans each time. Details: [docs/DEMO_RESULTS.md](docs/DEMO_RESULTS.md).

| | Result |
|---|---|
| Guests seated | 400 of 400, 0 hard violations (also checked independently of the solver) |
| Elders at warm tables | 18 of 20, and all 4 wheelchair-using elders; none in the draught |
| Wheelchair users at accessible tables | 10 of 10 |
| Families kept together | 110 of 110 |
| Total soft penalty | **104**, the same as the organiser's independent exact check of this sample (gap 0) |
| Late RSVP: the Sharma family, 5 guests | Seated at two neighbouring tables; **3 guests moved, 397 unchanged: 99.25% of the seating preserved**; no elder or wheelchair user moved; 0 hard violations |
| Impossible request: 16 more wheelchair users | Refused with the reason (54 accessible seats needed, 50 exist); nothing saved |
| Time from click to plan on screen | 2.3 s warm, 3.8 s on a cold start (solver: about 1.2 s) |

The 104 benchmark applies only to this sample and its scoring. The solver is a heuristic: it is not guaranteed to find the best possible plan.

## Screenshots

| | |
|---|---|
| ![Dashboard](docs/screenshots/frontend/01-dashboard.png) The dashboard, before a plan | ![Generated plan](docs/screenshots/frontend/02-generated-plan.png) A generated plan: the run, the hard rules, the quality |
| ![Floor plan](docs/screenshots/frontend/03-floor-plan.png) The floor plan | ![Guest search](docs/screenshots/frontend/04-guest-search.png) Guest search |
| ![Family highlight](docs/screenshots/frontend/05-family-highlight.png) A family highlighted, and why they sit there | ![Late RSVP](docs/screenshots/frontend/06-late-rsvp.png) A late RSVP |
| ![Before and after](docs/screenshots/frontend/08-before-after.png) Before and after: only the affected tables | ![Impossible request](docs/screenshots/frontend/09-infeasible-request.png) An impossible request, explained |
| ![Mobile](docs/screenshots/frontend/10-mobile-view.png) On a phone | ![Preservation](docs/screenshots/frontend/07-seating-preservation.png) The seating preserved |

The screenshots come from the running app, against sam local and DynamoDB Local, with the synthetic sample.

## Architecture on AWS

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

- **API Gateway** (HTTP API) routes nine endpoints ([docs/api.md](docs/api.md)), throttles every route, and lets only IAM-signed requests seed events.
- **Lambda** runs the API handlers and the four workflow steps, in Python 3.12 on arm64.
- **Step Functions** runs each solve or RSVP as a workflow; its **Map state** starts up to 8 solver attempts as parallel Lambda invocations and keeps the best.
- **DynamoDB** (on-demand) stores guests, tables, rules, every plan version and each run's attempts. Temporary data expires after 7 days.
- **Amplify Hosting** serves the page. **AWS SAM** (`backend/template.yaml`) defines everything, in `ap-south-1` (Mumbai).

**Deployment status: not deployed yet.** Everything above is defined in the template and tested locally with AWS's own local tools (SAM CLI, DynamoDB Local, Step Functions Local with mocked Lambda responses). Deploying and checking it on AWS is the next step; the checklist is [docs/AWS_HANDOFF.md](docs/AWS_HANDOFF.md).

For the public demo, the stack gives each visitor their own copy of the sample, under an unguessable id that expires after 7 days, so visitors cannot change each other's plans. CORS is limited to the page's own origin (a deploy parameter), and the page holds no keys.

## Technology

| Layer | Choice |
|---|---|
| Frontend | React 19, TypeScript, Vite; on AWS Amplify Hosting |
| API | Amazon API Gateway (HTTP API) |
| Compute | AWS Lambda, Python 3.12 (the solver uses only the standard library) |
| Workflow | AWS Step Functions, with a Map state |
| Database | Amazon DynamoDB, on-demand |
| Infrastructure | AWS SAM, region `ap-south-1` |
| Tests | pytest, moto, Vitest, Testing Library, Playwright |

## Run it locally

You need Python 3.12, Node.js 22.12 or later, and for the AWS tools Docker and the AWS SAM CLI. Set up once, from the repository root:

```sh
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && cd ..
cd frontend && npm ci && cd ..
```

**Quickest: the in-memory dev server** (no Docker):

```sh
backend/.venv/bin/python scripts/dev_server.py --seed demo   # the API on http://localhost:8787
cd frontend && npm run dev                                    # open http://localhost:5173
```

**With AWS's local tools** (the demo's Path A: the real Lambda handlers in sam local, and DynamoDB Local):

```sh
scripts/local_aws_up.sh                  # DynamoDB Local and the tables
scripts/sam_local_api.sh                 # the API on http://127.0.0.1:3000 (keep it running)
backend/.venv/bin/python scripts/reset_demo.py --endpoint-url http://127.0.0.1:8000
cd frontend && VITE_API_URL=http://127.0.0.1:3000 npm run dev -- --host localhost --port 5173 --strictPort
```

Then open http://localhost:5173/?event=demo. The full walkthrough is [docs/DEMO_CHECKLIST.md](docs/DEMO_CHECKLIST.md).

**Reset the demo** at any time: `scripts/reset_demo.py` restores the 400-guest sample and removes the event's plans and runs, in DynamoDB Local only. It refuses any other endpoint, never deletes tables, leaves other events alone, and has `--dry-run`.

## Tests

One command runs every check, as CI does on every push:

```sh
scripts/test_all.sh
```

Latest run: 174 backend unit tests (coverage 97.19% of the solver, repair, scoring and validation), 337 integration tests (97.74% of the whole backend; both gates require 85%), template and state machine validation with no findings, 148 frontend tests and the production build, and 10 end-to-end tests in Chromium. The three HTTP tests, which need a running API, passed against sam local. Details and the regression tests: [docs/testing.md](docs/testing.md).

## Known limitations

- Not yet deployed or measured on AWS; all figures above are local.
- The solver is a heuristic (greedy construction and simulated annealing). It matched the benchmark on the sample, but gives no optimality guarantee, and the benchmark exists only for the sample.
- One venue model: tables of equal capacity, a wheelchair counted as 2 seats (a setting in `backend/src/shaadi/models.py`).
- Guests come from the built-in sample event; there is no import of your own guest list yet, and no sign-in.
- There is no relaxed mode that lets elders sit in the draught; if no valid plan exists, the app explains why instead.

## Repository

| Path | What |
|---|---|
| `backend/src/shaadi/` | Solver, late-RSVP repair, scoring, validation, API handlers, stores, workflow steps |
| `backend/template.yaml`, `backend/statemachines/` | The AWS SAM template and the two state machines |
| `frontend/` | The React page |
| `scripts/` | Test runner, local AWS tools, demo reset and demo runs |
| `data/sample_event.json` | The synthetic sample: 400 made-up guests, generated by `scripts/generate_sample_event.py` with seed 2026 |
| `docs/` | API reference, testing, AWS handoff, demo checklist, script and results |

## Credits

Libraries and tools, each under its own licence: [React](https://react.dev) (MIT), [Vite](https://vite.dev) and its React plugin (MIT), [TypeScript](https://www.typescriptlang.org) (Apache-2.0), [Vitest](https://vitest.dev) (MIT), [Testing Library](https://testing-library.com) (MIT), [jsdom](https://github.com/jsdom/jsdom) (MIT), [Playwright](https://playwright.dev) (Apache-2.0), [pytest](https://pytest.org) and pytest-cov (MIT), [PyYAML](https://pyyaml.org) (MIT), [boto3](https://github.com/boto/boto3) (Apache-2.0), [moto](https://github.com/getmoto/moto) (Apache-2.0), [cfn-lint](https://github.com/aws-cloudformation/cfn-lint) (MIT-0), [asl-validator](https://github.com/ChristopheBougere/asl-validator) (MIT), [AWS SAM CLI](https://github.com/aws/aws-sam-cli) (Apache-2.0), and AWS's DynamoDB Local and Step Functions Local images (AWS's own licences). No code was copied from other projects. The guest names in the sample are random combinations of common first names and surnames; no real person is described.

## AI tools used

- **Claude Code** (Anthropic): wrote most of the code, tests and documentation in this repository, one step at a time, from the developer's prompts and at the developer's direction.
- **ChatGPT** (OpenAI): used by the developer for assistance outside the repository during the project.

## Licence

MIT. See [LICENSE](LICENSE).
