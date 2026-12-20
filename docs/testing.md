# Testing

## Run everything

```sh
scripts/test_all.sh            # a line per step, then a one-screen summary
scripts/test_all.sh --verbose  # also streams each step's output (CI uses this)
```

It runs five steps in order, and runs every step even after one fails. It exits non-zero if any step failed. The full output of each step is in `test-results/test_all/<step>.log`, which git ignores. Nothing calls AWS: the AWS parts run on moto and on offline validators, with dummy credentials.

| Step | What runs | Fails when |
|---|---|---|
| 1. Backend unit tests | `pytest -m "not integration"`: solver, repair, scoring, validation, models and CLI. | A test fails, or coverage of those modules is under 85%. |
| 2. Backend integration tests | `pytest -m integration`: API handlers with API Gateway v2 events, the in-memory store, DynamoDB and Step Functions on moto, the workflow runners, the state machine definitions run step by step, and the local HTTP server. | A test fails, or coverage of the whole backend package (both steps together) is under 85%. |
| 3. Template and state machines | `scripts/validate_infra.sh`: cfn-lint, `sam validate --lint`, and asl-validator on both state machines. | A validator reports a finding. |
| 4. Frontend unit tests and build | `npm test` (Vitest and React Testing Library), then `npm run build` (type-check and Vite build). | A test fails, or the type-check or build fails. |
| 5. End-to-end tests | `npm run test:e2e`: Playwright starts the local API and the UI, then drives Chromium. | A test fails. |

Why the unit step measures only the domain modules: the adapters (API handlers, stores, workflow runners, Lambda step handlers) wrap a store, boto3 or HTTP, so only the integration tests exercise them. Measured over the whole package, the unit tests alone reach 73%; over the modules they are responsible for, 97%. Step 2 then gates the whole package, with both steps' data combined.

A test that needs a store, the workflow runners, AWS mocks or HTTP is an integration test. Its module sets `pytestmark = pytest.mark.integration`. pytest runs with `--strict-markers`, so a misspelt marker is an error.

The HTTP test in `backend/tests/test_e2e_http.py` runs only with `SHAADI_API_URL` set, against sam local or a deployed API. `scripts/test_all.sh` skips it. Run it against sam local (`scripts/local_aws_up.sh`, then `scripts/sam_local_api.sh`):

```sh
cd backend && SHAADI_API_URL=http://127.0.0.1:3000 .venv/bin/python -m pytest tests/test_e2e_http.py -v
```

On 20 December 2026 its 3 tests passed that way in 2.4 s.

If Vitest stops with `Denied ID ...docs/api.md?raw` after `docs/api.md` changed, its module cache is stale: delete `frontend/node_modules/.vitest-cache` and run it again. CI always starts without that cache.

## What it needs

From the repository root:

```sh
cd backend && python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt && cd ..
cd frontend && npm ci && npx playwright install chromium && cd ..
```

You also need the AWS SAM CLI (CI pins 1.175.0) and Node.js 22.12 or later. `npx` fetches asl-validator 4.0.0 the first time.

## CI

`.github/workflows/ci.yml` runs `scripts/test_all.sh --verbose` on every push and pull request. It uses Ubuntu 24.04, Python 3.12, the current Node.js LTS (`lts/*`) and SAM CLI 1.175.0. The job has no AWS credentials, and it keeps the logs as the `test-logs` artifact for 14 days. The badge at the top of the README shows the latest run.

## The recorded demo and the screenshots

These need the Path A stack running (the SAM CLI's local API and DynamoDB Local, see `docs/DEMO_CHECKLIST.md`), so neither CI nor `scripts/test_all.sh` runs them. They have their own Playwright configuration, `frontend/playwright.demo.config.ts`, which serves the page at `http://localhost:5173` against `http://127.0.0.1:3000`.

```sh
scripts/demo_run.sh run-1                      # one recorded demo run: docs/demo-runs/run-1.json
cd frontend && SCREENSHOTS=1 npx playwright test -c playwright.demo.config.ts screenshots   # docs/screenshots/frontend/
```

- `scripts/demo_run.sh` resets the demo event (`scripts/reset_demo.py`), checks the API and the untouched sample, drives the page through the twelve demo steps (`frontend/e2e-demo/demo-run.spec.ts`), then compares DynamoDB Local's items with what the run saw (`scripts/check_demo_records.py`). The spec checks the hard rules and recomputes the score itself, from the event and the saved assignments. Results: `docs/DEMO_RESULTS.md`.
- `frontend/e2e-demo/screenshots.spec.ts` takes the 10 screenshots from the running app. Look at every image before committing it.
- The reset and the record check have their own tests, on moto: `backend/tests/test_reset_demo.py` (a reset restores the sample and removes only that event's plans and runs; it refuses a missing or non-local endpoint, an active run and missing tables; a partial failure is reported) and `backend/tests/test_check_demo_records.py`.

## Edge cases

- **Solver** (`backend/tests/test_solver_edge_cases.py`):
  - events that cannot be seated, each refused with its reason: more guests than seats, a wheelchair user with no accessible table, too little accessible space, apart rules that need more tables than exist, an elder with only draughty tables, and an elder in a wheelchair whose only accessible table is draughty;
  - tables of one seat;
  - a party of only elders: it fits a warm table; it never takes an empty draughty table; it is larger than any draught-free table; it has too few draught-free seats;
  - wheelchair users with few accessible tables.
- **Repair** (`backend/tests/test_repair_edge_cases.py`):
  - a late party larger than any free space at one table;
  - a late party larger than any table;
  - ten late RSVPs in a row on the 400-guest sample until the hall is full, then an eleventh that is refused while the plan stays as it was.
- **API** (`backend/tests/test_api_edge_cases.py`):
  - bodies over 16 KB, at exactly 16 KB, and measured after base64 decoding;
  - bodies that are not JSON, or not a JSON object, and base64 that does not decode;
  - an event that does not exist, on every route;
  - two solves started at the same moment, which finish as plan versions 1 and 2.
- **Hardening** (`backend/tests/test_hardening.py`):
  - a field given twice, `NaN`, `Infinity` and deep nesting are refused with a 400; an oversized base64 body is refused before it is decoded; names with control characters are refused;
  - a busy or unreachable database answers 503 with `Retry-After`, a refused call 500, and neither shows the error's details;
  - each request logs one JSON line, with no body and no guest names;
  - demo sessions: a copy of the sample that expires; the shared event read-only; seeding only with IAM;
  - a retried plan save is idempotent, on the in-memory store and on DynamoDB;
  - a failed run says what happened to the data, including when a save's outcome is unknown.

## Regression tests

One test for each bug found so far.

| Bug | Test |
|---|---|
| Messages said "the 1 tables" and "1 seat-equivalents". | `test_regressions.py::test_messages_use_the_singular_for_one` |
| The CLI's "Tables used" row printed nonsense. | `test_regressions.py::test_the_cli_reports_how_many_tables_the_plan_uses` |
| A party with no table that suits every member could crash the solver. | `test_regressions.py::test_a_party_that_no_one_table_suits_is_split_instead_of_crashing_the_solver`, and `test_a_late_party_that_no_one_table_suits_is_seated_too` |
| With only moves, swaps and party moves, annealing could not beat the greedy start's 272 (228 at best, by splitting families). The party exchange move fixed it. | `test_solver.py::test_sample_reaches_the_documented_quality_benchmark`, `test_annealing_is_never_worse_than_greedy` |
| A repair that needed a chain of moves found no plan. | `test_repair.py::test_a_repair_that_needs_a_chain_of_moves_is_found_by_the_wider_re_optimisation` |
| Keeping a family together missed the two-table option when no one-table plan applied. | `test_repair_edge_cases.py::test_a_late_party_larger_than_any_table_sits_at_two_close_tables`, `test_repair.py::test_the_sharma_family_sits_at_one_table_or_two_close_tables` |
| The seed function could not delete the event's old plans (IAM). | `test_regressions.py::test_the_seed_function_may_read_and_write_every_table_a_reseed_changes` |
| sam local passed table logical ids as table names. | `test_regressions.py::test_sam_local_gets_the_real_table_names` |
| Step Functions Local rejected the state machine's Map fields. | `test_regressions.py::test_the_step_functions_local_copy_uses_the_map_fields_it_reads` |
| A failed run's error was missing when DescribeExecution had none. | `test_sfn_runner.py::test_a_failure_without_error_or_cause_is_read_from_the_last_history_event` |
| `scripts/show_local_tables.py` printed "1 items". | `test_regressions.py::test_the_local_table_report_says_1_item` |
| Found in Step 9: the feasibility check compared accessible seats in total, so wheelchair users passed it with only 1-seat or 3-seat accessible tables, and the solver then failed with a vague reason. Each table takes `capacity // 2` wheelchair users. | `test_validation.py::test_each_wheelchair_user_needs_two_seats_at_one_accessible_table`, `test_one_seat_accessible_tables_cannot_take_a_wheelchair`, `test_elders_who_use_wheelchairs_need_two_seats_at_one_accessible_table_away_from_the_draught`; `test_solver_edge_cases.py::test_a_wheelchair_user_cannot_sit_at_one_seat_accessible_tables`, `test_each_accessible_table_takes_only_as_many_wheelchairs_as_fit_at_it` |
| Found in Step 9: the latest plan and the diff of an event that does not exist said "No plan has been saved", as if the event existed. | `test_api_edge_cases.py::test_every_route_says_when_the_event_does_not_exist` |
| The legend's sample chips were counted as moved and new guests. | `FloorPlan.test.tsx`: "marks only guests as moved or new, not the legend that explains the marks" |
| The seats a wheelchair user takes were worked out from the event's counts even for a shorter guest list, giving 11. | `plan.test.ts`: "falls back to 2 when the counts cannot say" |
| The fingerprint's JSON did not match Python's for non-ASCII text. Found in Step 9: nor for DEL (U+007F). | `data.test.ts`: "writes JSON as Python's json.dumps(...) does", "escapes DEL and every character above it, as Python does" |
| Web Crypto is missing on plain-HTTP LAN addresses and in jsdom, so the fingerprint failed there. | `data.test.ts`: "hashes like SHA-256 everywhere" |
| Search said "1 guests". | `search.test.ts`: "finds a guest by id, a party by id, and a table with the guests seated there" |
| The "moved" part of the stayed/moved bar had 2.78:1 contrast. | `styles.test.ts`: "give the stayed and moved parts of the preservation bar at least 3:1 on the panel" |
| The hall map's accessible name included its whole description. | `FloorPlan.test.tsx`: "shows the stage, entrance and step-free route only for the known sample hall" |
| An unconfirmed run's step said "Saved as plan version 2". | `App.test.tsx`: "does not claim success when the latest plan is not the one the run saved" |
| A wait under a second was reported as "after 0 s". | `App.test.tsx`: "stops waiting after a while, says the run may still finish, and checks it on request" |
| The comparison's caption did not say what its shares were out of. | `ComparisonPanel.test.tsx`: "leads with the share of existing seating preserved, computed from the two plans" |
| The hall map's "Accessible" key was invisible (an undefined colour variable). | `e2e/layout.spec.ts`: "the hall map key shows the accessible-table ring" |
| The quality tiles left an empty column at 1440 px, squeezing "400 of 400" onto two lines. Found by CI: in Linux's wider default font (DejaVu Sans) it was on two lines again, and on macOS too at 1366 and 1280 px. | `e2e/layout.spec.ts`: "the seating quality tiles fill one row, each value on one line, in any font" |
| In the RSVP form, the age box was too wide and Remove did not sit at the end of each guest's row. Found by CI: in Linux's wider font, Remove still moved to a line of its own, because the row fitted with only 2 px to spare. | `e2e/layout.spec.ts`: "the late RSVP form keeps each guest on one line, with Remove at the end, in any font" |
| The dev server's rate limiter never throttled: an empty limiter has length 0, so `if limiter` treated it as off. | `test_dev_server.py`: `test_writes_are_throttled_with_429_and_retry_after_but_polling_never` |
| The Lambda logs carried the AWS SDK's INFO line saying where it found credentials. | `test_hardening.py`: `test_configure_writes_json_and_quietens_the_aws_sdk` |
| In the hall map, the label of T07 was crossed by the ring of accessible table T01 above it. | `e2e/layout.spec.ts`: "the hall map labels the changed tables over a halo, so no ring crosses a label" |

Those two tests check the three desktop sizes in the page's own font and then in a wide one: Verdana, or DejaVu Sans where Verdana is missing. A layout that fits only macOS's system font therefore fails on a Mac too, not just in CI.

`e2e/layout.spec.ts` also checks that no page scrolls sideways at the five sizes the UI was reviewed at (1440, 1366, 1280, 768 and 390 px wide), with a plan and a late RSVP on screen.
