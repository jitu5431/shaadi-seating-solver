# Demo results: three recorded local runs

> This describes the first version of the page (one fixed hall). The page has since been replaced; see the README.

Three complete runs of the Path A demonstration (`docs/DEMO_CHECKLIST.md`), recorded on 20 December 2026 between 05:00 and 05:02 IST. Each ran on **this machine only**: the AWS SAM CLI's local API (`sam local start-api`, the real Lambda handlers in the Lambda Python 3.12 arm64 image) and DynamoDB Local. **Nothing here was measured on AWS**; the deployed stack is measured in Step 12 (Path B).

**Result: 3 of 3 runs passed every step.** All three produced the same plans, to the guest.

## How a run is measured

`scripts/demo_run.sh run-N` does one run:

1. Resets the `demo` event in DynamoDB Local with `scripts/reset_demo.py` (the seed-2026 sample, no plans, no runs), and checks the API's health, the 400 guests and that no plan exists.
2. Drives the real UI in Chromium through the twelve demo steps (`frontend/e2e-demo/demo-run.spec.ts`): solve; check the hard rules; check the score; search for a guest and see their family; the two uncles; the Sharma family's late RSVP; the preservation figures; every moved guest; a page refresh; the impossible request; the plan left unchanged.
3. Compares DynamoDB Local's items with what the run saw (`scripts/check_demo_records.py`, 21 checks): plan versions 1 and 2 with the right executions, scores and seating, the 405 guests, and the three execution records.

The spec does not trust the solver's own bookkeeping: it checks the five hard rules and recomputes the total soft penalty from the event and the saved assignments, and it computes the moved guests from the two saved plans before comparing them with the API's diff and the page. Nothing in it expects a particular seating or score. The raw records are in `docs/demo-runs/run-1.json` to `run-3.json`.

Run 1 started right after sam local was restarted, so the first call of each Lambda function created its container (a cold start; the API functions' first calls came from the script's health and event checks, the solve, execution, RSVP and diff functions' from the run itself). Runs 2 and 3 found every container warm.

## The three runs

| Measurement | Run 1 (cold) | Run 2 (warm) | Run 3 (warm) |
|---|---|---|---|
| Guests before / after | 400 / 405 | 400 / 405 | 400 / 405 |
| **Solve** | | | |
| Solver time, slowest of the 4 parallel attempts | 1.155 s | 1.176 s | 1.210 s |
| Lambda duration of the solve request (sam local's REPORT line) | 1.861 s | 1.363 s | 1.362 s |
| `POST /solve`, as the browser saw it | 2.480 s | 1.452 s | 1.408 s |
| Click to the saved plan on screen | 3.819 s | 2.305 s | 2.252 s |
| Attempts (scores) | 4 (104, 104, 104, 132) | 4 (104, 104, 104, 132) | 4 (104, 104, 104, 132) |
| Total soft penalty (gap to 104) | 104 (0) | 104 (0) | 104 (0) |
| Penalties: elder warmth + family split + seat balance | 80 + 0 + 24 | 80 + 0 + 24 | 80 + 0 + 24 |
| Hard violations (API / independent check) | 0 / 0 | 0 / 0 | 0 / 0 |
| Elders at warm tables | 18 of 20 | 18 of 20 | 18 of 20 |
| Wheelchair users at accessible tables | 10 of 10 | 10 of 10 | 10 of 10 |
| Families kept together | 110 of 110 | 110 of 110 | 110 of 110 |
| Occupancy (seat-equivalents: tables) | 10: 6, 9: 30, 8: 10 | same | same |
| **Late RSVP: Sharma family, 5 guests** | | | |
| Solver time, slowest of the 2 attempts | 0.016 s | 0.037 s | 0.016 s |
| Lambda duration of the RSVP request | 0.603 s | 0.422 s | 0.214 s |
| `POST /rsvp`, as the browser saw it | 1.056 s | 0.541 s | 0.331 s |
| Click to the comparison on screen | 1.958 s | 1.389 s | 1.155 s |
| Where the family sits | T07 and T16, next to each other | same | same |
| Existing guests moved / unchanged | 3 / 397 | 3 / 397 | 3 / 397 |
| Seating preserved | 99.25% | 99.25% | 99.25% |
| Elders or wheelchair users moved | 0 | 0 | 0 |
| Hard violations (API / independent check) | 0 / 0 | 0 / 0 | 0 / 0 |
| Total soft penalty of plan 2 | 208 | 208 | 208 |
| **Impossible request: 16 wheelchair users** | | | |
| Click to the explanation on screen | 0.656 s | 0.649 s | 0.639 s |
| Outcome | Refused: 54 accessible seat-equivalents needed, 50 exist. Nothing saved. | same | same |
| **Afterwards** | | | |
| Plan versions in DynamoDB Local | 1, 2 | 1, 2 | 1, 2 |
| Plan 2 unchanged by the refused request (same execution, same seating) | yes | yes | yes |
| Browser errors or warnings | 0 | 0 | 0 |
| HTTP errors | 2 × 404 "no plan yet" on first load (expected) | same | same |
| Server warnings | 2 lines, both the refused request (expected) | same | same |
| Whole run, twelve steps, automated | 11.1 s | 8.5 s | 7.9 s |
| **Status** | **PASS** | **PASS** | **PASS** |

The moved guests were the same in every run: G199 (T07 to T17), and G200 and G201, a party of two, together from T16 to T35. To make room, the repair moved only whole parties without elders or wheelchair users, and split none.

### Summary over the three runs

| Timing | Min | Median | Max | Mean |
|---|---|---|---|---|
| Solve: slowest attempt's solver time | 1.155 s | 1.176 s | 1.210 s | 1.180 s |
| Solve: Lambda duration | 1.362 s | 1.363 s | 1.861 s | 1.528 s |
| Solve: `POST /solve` in the browser | 1.408 s | 1.452 s | 2.480 s | 1.780 s |
| Solve: click to plan on screen | 2.252 s | 2.305 s | 3.819 s | 2.792 s |
| RSVP: slowest attempt's solver time | 0.016 s | 0.016 s | 0.037 s | 0.023 s |
| RSVP: Lambda duration | 0.214 s | 0.422 s | 0.603 s | 0.413 s |
| RSVP: `POST /rsvp` in the browser | 0.331 s | 0.541 s | 1.056 s | 0.643 s |
| RSVP: click to comparison on screen | 1.155 s | 1.389 s | 1.958 s | 1.501 s |
| Impossible request: click to explanation | 0.639 s | 0.649 s | 0.656 s | 0.648 s |

- **Success rate:** 3 of 3 runs (100%), each passing all twelve steps and all 21 record checks.
- **Variation:** none in the results; the solver is seeded, so the same input gives the same plans. Only the timings varied. The cold run's solve took about 1.5 s longer from click to screen than the warm runs; most of that is creating the Lambda containers (sam local's `POST /solve` took 1.0 s longer, its Lambda duration 0.5 s longer, which includes the first imports).
- **Solver time versus end-to-end time:** the 4 attempts ran in parallel processes inside the solve function: their solver times add up to about 4.6 s, while the slowest one took about 1.2 s. The rest of the end-to-end time is the workflow's other steps, DynamoDB Local, the container and the HTTP round trips, and the page loading the saved plan.
- **In sam local the solve runs inside `POST /solve`** (`WORKFLOW_BACKEND=local`), so the page's "Preparing request" stage includes it. On AWS, `POST /solve` only starts a Step Functions execution, and "Optimizing seating" covers the solve.

## The 104 benchmark

The organiser's independent exact optimisation check of this sample, with this table configuration and these scoring weights (`backend/src/shaadi/config.py`), reported a total soft penalty of 104: elder warmth 80, family split 0, seat balance 24 (`CLAUDE.md`, "Step 3 quality benchmark"). The heuristic's plan in all three runs scored 104, a gap of 0. That number applies only to the seed-2026 sample and this scoring; another event has no such reference. The heuristic (greedy construction, then simulated annealing) does not guarantee a globally optimal plan, and these runs do not show that it always finds one: they show it found a plan matching the benchmark on this sample, with these seeds.

The late RSVP's result matches the reference repair result recorded for this sample: 400 original guests and 5 new ones, 3 existing guests moved, 397 unchanged, 99.25% of the seating preserved, no elder or wheelchair user moved, no hard violation.

## Environment

| | |
|---|---|
| Machine | Apple M1, 8 cores, 8 GB, macOS 26.6.2 |
| Docker | Docker Desktop, engine 29.10.1, 8 CPUs and 3.8 GB for containers |
| API | AWS SAM CLI 1.175.0, `sam local start-api` with `--warm-containers LAZY`; image `public.ecr.aws/lambda/python:3.12-rapid-arm64` (Python 3.12, arm64). The API functions have 256 MB, as in `template.yaml`. Locally the solve function runs the 4 attempts itself, as parallel processes on the CPUs Docker gives it; on AWS each attempt runs in its own 1,792 MB function. |
| Database | DynamoDB Local 3.3.2 (`amazon/dynamodb-local:3.3.2`), in memory |
| UI | React 19.3.1, Vite 8.4.4 dev server at http://localhost:5173 |
| Browser | Playwright 1.66.1, Chromium (headless), 1440 × 900 |
| Tools | Python 3.12.16, Node.js 22.20.0 |

## Limitations of these measurements

- **Local, not AWS.** sam local emulates API Gateway and runs the functions in Docker on a laptop, with the workflow inside the API function; DynamoDB Local runs in memory. Step Functions, the API Gateway IAM authorizer, Amplify and real network latency are not part of these numbers. Times on AWS will differ, in either direction.
- **Three runs on one machine** say the demo works reliably here; they say nothing about production-scale load or reliability.
- **Automated clicks.** Playwright clicks as soon as the page is ready, so the whole-run times are far shorter than a narrated demo. The per-step times are what a presenter would see.
- **Browser timings** include Playwright's own small overhead (a few milliseconds). Server times come from each attempt's measured `solve_seconds` and sam local's REPORT lines.
- **One sample.** The quality figures hold for the seed-2026 sample and its fixed seeds; another event or other seeds give other plans and scores.
