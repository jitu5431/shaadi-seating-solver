# AWS handoff checklist

The project is built and tested offline (see "Offline mode" in `CLAUDE.md`). This file lists every check that only real AWS can answer, so the AWS step goes quickly once the keys arrive.

**Status (20 December 2026): deployed and checked on AWS.** The results are in "Checked on AWS" just below. The boxes further down are the original checklist.

## The four-tab app, checked on AWS (20 December 2026, evening)

Deployed with `scripts/deploy_aws.sh` to the same stack and Amplify app, without `MAIL_FROM` (emails off; WhatsApp links work). The update added the `shaadi-desk` table and the `shaadi-desk` function.

| Check | Result on AWS |
|---|---|
| Deploy | `sam deploy` passed after one fix: the script passed an empty `MailFrom=`, which SAM rejects. It now passes `MailFrom` only when `MAIL_FROM` is set. |
| Browser tests | `frontend/e2e/desk.spec.ts`, all 5, against `https://main.dlbdqziec6e2c.amplifyapp.com`: pass, no retries (31.8 s). |
| Step Functions | Each "Seat everyone" is a `shaadi-solve` execution with `keepGroups`; its 4 Map iterations start in the same millisecond. About 10 s cold, 0.9 s warm. |
| Failure path | Too few seats: FAILED with "Not enough seats: ... Add at least 1 seat.", and the plan is unchanged. |

## Checked on AWS (20 December 2026)

Stack `shaadi-seating-solver` in ap-south-1. API `https://kd39zor05i.execute-api.ap-south-1.amazonaws.com`. Page `https://main.dlbdqziec6e2c.amplifyapp.com` (Amplify Hosting, manual deployment of `frontend/dist`: the Amplify app is not connected to GitHub, because the deploying account has no admin rights on the repository).

| Check | Result on AWS |
|---|---|
| A4, A5 | $5 monthly budget with email alerts. Lambda concurrency was 10; an increase to 1,000 was requested. |
| D1 to D5 | `sam validate --lint`, `sam build` and `sam deploy` passed. `backend/samconfig.toml` holds the settings, with no secrets. |
| L1 | `/health`: `store` dynamodb, `workflow` aws, `access` sessions. |
| L2 | Unsigned seed 403; signed seed 200 with 400 guests, 110 parties, 46 tables, 1 rule, 410 needed, 460 seats. |
| L3, L3b | `GET /events/demo` 200. `POST /sessions` 201 with a `session-` id expiring in 7 days. A solve on `demo` 403. |
| L4, L5 | Solve of 4 attempts x 5 s: SUCCEEDED, plan version 1, **score 104** (gap 0 to the benchmark), 0 hard violations. Attempt scores 104, 104, 104, 132, each stopped by iterations after 1.2 to 1.5 s. Click to finished plan: about 13 s cold, 3.9 s warm. |
| L6, L7 | Sharma family RSVP: SUCCEEDED, version 2, **3 guests moved**, 0 protected guests moved, family at T07 and T16. Diff: 5 added, 3 moved. |
| L8 | 404 unknown event, 400 for 12 attempts, 409 RSVP without a plan, 400 bad execution id. |
| L9 | Preflight from the Amplify origin gets `access-control-allow-origin`; from `https://example.com` it gets none. |
| L10 | Sequential `POST /sessions` never exceed 1 a second (each takes over a second). Six concurrent ones: two 429s. |
| L11, L15 | The impossible RSVP: FAILED with a readable reason (accessible space), plan stays at version 2. |
| L13 | The four Map iterations of the solve start in the same millisecond. |
| C1 | Five tables, PAY_PER_REQUEST, TTL enabled on all. |
| C3 | 13 functions, all python3.12 on arm64; the attempt step has 1,792 MB, the others 256 MB. |
| C6 | Log group `/shaadi-seating-solver/functions`, 7 days, JSON lines; event ids are shortened in logs. |
| F4 | Headless Chromium on the Amplify URL: the page made its own copy, solved (plan version 1) and seated the Sharma family (version 2, 99.25% unchanged). |

**Bug found only on AWS, now fixed:** `GET /plans/latest` and `GET /diff` on an event with no plan answered 500, because their roles could not read the guests, tables and rules tables (DynamoDB Local does not enforce IAM). The template now grants them read access, and `tests/test_regressions.py` checks it.

Still to do by hand: the demo video (section 7). Section 0 is offline work: a tick there means done and tested on this machine.

Who does each item:

- **(you)**: a manual step for you, in the AWS console or your terminal.
- **(Claude)**: Claude runs it, but only after you say so. Anything that creates or deletes AWS resources also needs your explicit approval first.

## What the offline tests already cover, and what still needs AWS

| Area | Checked offline | Still needs real AWS |
|---|---|---|
| DynamoDB storage | `DynamoStore` passes the store contract tests on moto and on DynamoDB Local 3.3.2: paging, conditional plan versions, the RSVP transaction (plan and new guests together), TTL on attempts and executions. A test keeps the table definitions identical to `template.yaml`. | Real error codes for a lost conditional write or transaction, reserved words, TTL deletion, latency. A plan record is about 7.5 KB, far below the 400 KB item limit. |
| Step Functions | `StepFunctionsRunner` passes on moto (start, describe, stop) and on a stub client (every end state, error parsing). Both state machines pass asl-validator. A test runs both definitions, state by state, with the real step handlers on the sample, and checks that their states match the local runner's steps. The solve state machine runs in Step Functions Local with mocked Lambda responses, including its failure path. | The state machines on AWS: the Lambda invocations, the Map state's parallelism, payload sizes and the error text from a failing step (L12 to L16). |
| API handlers | Handler tests with API Gateway v2 event fixtures (`test_api.py`, `test_hardening.py`): validation, error codes, demo sessions and the IAM-only seed. The examples in `docs/api.md` run as contract tests. `sam local start-api` runs the real handlers in the Lambda Python 3.12 arm64 image against DynamoDB Local; the end-to-end HTTP test and three recorded demo runs pass through it (`docs/DEMO_RESULTS.md`). | The real API Gateway in front of them: routes, the IAM authorizer on the seed route (sam local does not emulate it), CORS, throttling, payload limits. In sam local the API functions run the workflow themselves (`WORKFLOW_BACKEND=local`), so starting a real state machine is checked only on AWS. |
| Template | cfn-lint 1.64.0, `sam validate --lint` and `sam build` pass offline. On 20 December, `sam build` built all 13 functions. | `sam deploy`, IAM permissions, quotas. |
| Solver | 400-guest sample, 4 attempts of 5 s in parallel: total soft penalty 104 (gap 0) on this machine. | Speed on Lambda (arm64): an attempt that runs out of time stops with `stopped_by: "time"` and may score worse. |
| Web UI | Vitest component and page tests against the `docs/api.md` examples. Playwright end-to-end tests against the real API handlers on the in-memory dev server: a plan, a late RSVP and its comparison, a party that cannot be seated, search and print. Three recorded demo runs against sam local and DynamoDB Local. `npm ci` and the production build. | The Amplify build, the page on its Amplify URL calling the real API (F1 to F4), and the run times on AWS. Every time the page shows is measured in the browser; the local figures say so. |

## 0. Offline work before deploying

These are not AWS checks, but the deploy depends on them:

- [x] **W1.** State machines (Amazon States Language) for solve and RSVP: `backend/statemachines/solve.asl.json` and `repair.asl.json`. ValidateAndPrepare, then the Map state SolveAttempts (MaxConcurrency 8), then SelectBest, then SavePlan. Lambda service errors are retried; any other error goes to the Fail state WorkflowFailed, which keeps the step's readable message.
- [x] **W2.** Lambda handlers for the steps: `backend/src/shaadi/step_handlers.py`, around the steps in `workflow.py`. Each attempt writes its full plan to `shaadi-attempts` and returns only `{attemptId, score, metrics}`.
- [x] **W3.** `template.yaml`:
  - the two state machines and the four step functions;
  - the new routes: `GET /health`, `POST /events/{eventId}/solve`, `GET /executions/{executionId}`, `POST /events/{eventId}/rsvp` and `GET /events/{eventId}/diff`;
  - for the API functions: `WORKFLOW_BACKEND=aws`, `SOLVE_STATE_MACHINE_ARN` and `RSVP_STATE_MACHINE_ARN`, with `states:StartExecution` on their own state machine only, and `states:DescribeExecution` and `states:GetExecutionHistory` on the two state machines' executions.
- [x] **W4.** `docs/iam/shaadi-deployer-policy.json` covers Step Functions, with the permissions that the CloudFormation resource schema of `AWS::StepFunctions::StateMachine` lists for create, update and delete:
  - create, update, delete, describe and tag the state machines `arn:aws:states:ap-south-1:ACCOUNT_ID:stateMachine:shaadi-*`;
  - `iam:PassRole` of the stack's roles to `states.amazonaws.com` as well as `lambda.amazonaws.com`;
  - `s3:GetObjectVersion` as well as `s3:GetObject` on the SAM artifact objects, from which CloudFormation reads the uploaded definitions.

  No KMS permissions: the template uses no customer-managed key. The IAM linter parliament 1.6.4 finds nothing in the new statements. Its 4 findings on older lines are false positives: the SAM transform's ARN, whose account is `aws`, and 3 actions newer than its data, which the CloudFormation resource schemas list.
- [x] **W5.** Run the template locally: `sam build`, then `sam local start-api` against DynamoDB Local, with the end-to-end HTTP test. See "What ran on this machine" below.
- [x] **W6.** Run the solve state machine in Step Functions Local with a mock configuration. See below.

### What ran on this machine (Step 7)

Every tool ran in Docker or on this machine, with dummy credentials. None of them called AWS. The terminal output of each is in `docs/screenshots/`.

| Tool | Command | Result | Output |
|---|---|---|---|
| cfn-lint 1.64.0, `sam validate --lint` (SAM CLI 1.175.0), asl-validator 4.0.0 | `scripts/validate_infra.sh` | No findings. Template valid. Both state machine definitions valid. | `01-validate-infra.txt` |
| `sam build` | `cd backend && sam build` | Build Succeeded: 12 functions, python3.12, arm64. | |
| DynamoDB Local 3.3.2 | `scripts/local_aws_up.sh` | Container up on 127.0.0.1:8000, 5 tables created. | `02-dynamodb-local-up.txt` |
| Integration tests on DynamoDB Local | `cd backend && AWS_ENDPOINT_URL=http://localhost:8000 .venv/bin/python -m pytest` | 344 passed, 3 skipped (the HTTP tests, which need `SHAADI_API_URL`). | `03-integration-tests-dynamodb-local.txt` |
| `sam local start-api`: the real Lambda handlers in the Lambda Python 3.12 arm64 image, against DynamoDB Local | `scripts/sam_local_api.sh` | 8 routes on http://127.0.0.1:3000. | `04-sam-local-start-api.txt` |
| End-to-end HTTP test through sam local | `cd backend && SHAADI_API_URL=http://127.0.0.1:3000 .venv/bin/python -m pytest tests/test_e2e_http.py -v -s` | 3 passed. Solve: version 1, total soft penalty 104 (gap 0 to the benchmark), 0 hard violations. RSVP of the Sharma family: version 2, at T07 and T16, 3 guests moved, 0 elders or wheelchair users moved, 0 hard violations. | `05-e2e-through-sam-local.txt` |
| Items in DynamoDB Local | `backend/.venv/bin/python scripts/show_local_tables.py` | 405 guests, 46 tables, 1 rule, plans 1 and 2, and the attempts and executions of both runs. | `06-dynamodb-local-items.txt` |
| The sample event in DynamoDB Local | `curl -X POST http://127.0.0.1:3000/events/demo/seed` through sam local, then `aws dynamodb query --endpoint-url http://localhost:8000 ...` | The API answers; DynamoDB Local holds 400 guests, 46 tables and 1 rule for `demo`, and the event read back equals `data/sample_event.json`. | `08-sample-event-in-dynamodb-local.txt` |
| Step Functions Local, with mocked Lambda responses | `backend/.venv/bin/python scripts/stepfunctions_local.py mocks`, then `docker compose -f docker-compose.local.yml --profile stepfunctions up -d stepfunctions-local`, then `... stepfunctions_local.py run` | HappyPath: SUCCEEDED through ValidateAndPrepare, SolveAttempts (3 RunAttempt iterations), SelectBest and SavePlan. NoSuchEvent: FAILED at ValidateAndPrepare into WorkflowFailed, with the error "There is no event 'nope'. Create it with POST /events/nope/seed." | `07-stepfunctions-local.txt` |

To stop the local stand-ins: stop `scripts/sam_local_api.sh` with Ctrl+C, then `docker compose -f docker-compose.local.yml --profile stepfunctions down`.

### What ran on this machine (Step 10, 20 December 2026)

Again with dummy credentials, and nothing called AWS.

| What | Command | Result |
|---|---|---|
| Every check | `scripts/test_all.sh` | All 5 steps passed: 174 backend unit tests (coverage 97.19% of the domain modules), 337 integration tests (97.74% of the whole backend), no infrastructure findings, 148 frontend tests and the build, 10 end-to-end tests. |
| The three HTTP tests, through sam local | `cd backend && SHAADI_API_URL=http://127.0.0.1:3000 .venv/bin/python -m pytest tests/test_e2e_http.py -v` | 3 passed in 2.4 s. |
| Three recorded demo runs: sam local, DynamoDB Local and the real UI | `scripts/demo_run.sh run-1` (then `run-2`, `run-3`) | 3 of 3 passed every step, and DynamoDB Local matched each run (21 checks). Details in `docs/DEMO_RESULTS.md`. |
| Demo reset, DynamoDB Local only | `backend/.venv/bin/python scripts/reset_demo.py --endpoint-url http://127.0.0.1:8000` | Restores the sample event, removes its plans and runs, keeps other events. Refuses AWS endpoints. |
| The 10 screenshots, from sam local and DynamoDB Local | `cd frontend && SCREENSHOTS=1 npx playwright test -c playwright.demo.config.ts screenshots` | `docs/screenshots/frontend/`, inspected one by one. |

What the local runs do not show, and why:

- **sam local does not start the state machines.** `backend/env.local.json` sets `WORKFLOW_BACKEND=local`, so the API functions run the four workflow steps themselves. On AWS they start the real state machines (L12 to L16).
- **Step Functions Local ran with mocked Lambda responses.** `mocks` recorded them by running the real steps on the sample, but no Lambda code ran inside Step Functions Local, so the Map state's parallelism is not shown there.
- **Step Functions Local reads only the older Map field names.** Its last image (May 2024) rejects `ItemProcessor` and `ItemSelector` as a syntax error. `stepfunctions_local.py` renames them to `Iterator` and `Parameters` for the local run only. The repo keeps the current names, which AWS reads and asl-validator accepts.
- **Step Functions Local's DescribeExecution leaves out `error` and `cause`.** `StepFunctionsRunner` then reads them from the execution's last history event. On AWS, DescribeExecution should include them (L15).

### Checked again before deploying (Step 11, 20 December 2026)

Offline, with telemetry off; nothing called AWS.

| What | Result |
|---|---|
| `cd backend && sam build` (SAM CLI 1.175.0) | Build Succeeded: 13 functions, python3.12, arm64. These are Step 7's 12 plus `CreateSessionFunction` (`POST /sessions`, Step 10). No packages are added: the functions need only the standard library and the runtime's boto3. |
| `sam local start-api` (the Step 10 runs) | 9 routes mounted, `/sessions` included. |
| SAM CLI's own check for `sam deploy --guided` (its `auth_per_resource`, run on `template.yaml`) | Every one of the 9 functions counts as having authentication, because the HTTP API has an `Auth` block (`EnableIamAuthorizer`). So the guided deploy will not ask "*... has no authentication. Is this okay?*" (D3). |
| `docs/iam/shaadi-deployer-policy.json` | 10 `ACCOUNT_ID` placeholders, all to replace (A2). |

## 1. Account and sign-in (you)

- [ ] **A1.** Turn on MFA for the root user. Then stop using root.
- [ ] **A2.** Create the IAM user `shaadi-deployer` with console access, which `aws login` needs. Attach these policies:
  - [ ] `shaadi-deployer-deploy`: a customer-managed policy made from `docs/iam/shaadi-deployer-policy.json`, with `ACCOUNT_ID` replaced by your 12-digit account ID (10 places). It covers the current template: the state machines, the functions' log group (the permissions that the CloudFormation schema of `AWS::Logs::LogGroup` lists for a group with a name and a retention period), and `execute-api:Invoke` on the seed route, so that this user can seed events with signed requests (L2).
  - [ ] `SignInLocalDevelopmentAccess` (AWS managed), for `aws login`.
  - [ ] `AmazonDynamoDBReadOnlyAccess`, `AWSLambda_ReadOnlyAccess`, `CloudWatchLogsReadOnlyAccess` and, once the state machines exist, `AWSStepFunctionsReadOnlyAccess`, for the checks below.
- [ ] **A3.** Turn on MFA for `shaadi-deployer`.
- [ ] **A4.** Create a budget alert: Billing and Cost Management, then Budgets, then a monthly cost budget of $5 with an email alert at 80%.
- [ ] **A5.** Check Lambda quotas in ap-south-1: Service Quotas, then AWS Lambda, then **Concurrent executions**. New accounts often get only 10. A solve runs up to 8 attempt functions at once, besides the API functions. If it shows 10, request 1,000 straight away, because approval can take a while. The planned 1,792 MB for solver functions fits under the default memory limit of 3,008 MB.
- [ ] **A6.** Sign in and check who you are:

  ```sh
  aws login --region ap-south-1
  aws sts get-caller-identity          # expect arn:aws:iam::<account>:user/shaadi-deployer
  aws configure get region             # expect ap-south-1
  ```

## 2. Deploy (Claude, after you write "deploy approved")

- [ ] **D1.** `sam validate --lint`. This already passes offline (`scripts/validate_infra.sh`); run it again just before deploying.
- [ ] **D2.** `sam build`. This also passes offline.
- [ ] **D3.** `sam deploy --guided`, answering its prompts, in this order:
  - Stack Name: `shaadi-seating-solver`. AWS Region: `ap-south-1`.
  - Parameter AllowedOrigin: keep the default, `http://localhost:5173`, on this first deploy. The Amplify app does not exist yet; F3 sets its origin.
  - Confirm changes before deploy: **y**.
  - Allow SAM CLI IAM role creation: **y**.
  - Disable rollback: **n**.
  - Save arguments to configuration file: **y** (`samconfig.toml`, environment `default`).

  SAM CLI 1.175.0 asks nothing about authentication for this template (see "Checked again before deploying"): it counts a route as authenticated when the HTTP API has an `Auth` block. That does not make the routes private. Only the seed route needs IAM (L2). The other 8 routes are public by design, protected by the demo sessions, CORS and throttling (section 5). If a SAM version does ask "*... has no authentication. Is this okay?*" for one of those 8 functions, answer **y**. It must never ask about `SeedEventFunction`: if it does, answer **n** and stop, because the seed route has lost its `AWS_IAM` authorizer.
- [ ] **D4.** Read `samconfig.toml` to make sure it holds no secrets, then commit it. It also keeps `AllowedOrigin` among its `parameter_overrides`; F3 changes it.
- [ ] **D5.** Note the `ApiUrl` output. The checks below use `API=<that URL>`.

## 3. The live API and its state machines (Claude)

- [ ] **L1.** `curl -s $API/health`: 200, with `"store": "dynamodb"` and `"workflow": "aws"`.
- [ ] **L2.** Seeding needs IAM. `curl -s -X POST $API/events/demo/seed` without a signature: 403 from API Gateway. Signed with your own credentials (curl 7.75 or later signs requests itself):

  ```sh
  eval "$(aws configure export-credentials --format env)"   # this terminal only; never paste the values anywhere
  curl -s -X POST "$API/events/demo/seed" --aws-sigv4 "aws:amz:ap-south-1:execute-api" \
    --user "$AWS_ACCESS_KEY_ID:$AWS_SECRET_ACCESS_KEY" -H "x-amz-security-token: $AWS_SESSION_TOKEN"
  ```

  200, with counts of 400 guests, 110 parties, 46 tables, 1 rule, 410 seat-equivalents needed and 460 seats.
- [ ] **L3.** `curl -s $API/events/demo`: 200, and the event equals `data/sample_event.json` (compare with `Event.from_dict`).
- [ ] **L3b.** A visitor's own copy: `curl -s -X POST $API/sessions`: 201, with an `eventId` of `session-` and 24 hex digits, the counts of L2, and `expiresAt` 7 days ahead. Set `EVENT=<that id>`: L4 to L11 use it. `POST $API/events/demo/solve` answers 403 (`forbidden`): on the public demo the shared event is read-only.
- [ ] **L4.** `curl -s -X POST $API/events/$EVENT/solve -H 'content-type: application/json' -d '{"attempts": 4, "seconds": 5, "seed": 1}'`: 202. Then poll `GET $API/executions/<id>` until it shows `SUCCEEDED`. `result.attempts` has 4 entries. Note how long it took (cold and warm) for the demo.
- [ ] **L5.** `curl -s $API/events/$EVENT/plans/latest`: version 1, with `metrics.hard_violations` 0. Record the actual score and its gap to 104, and each attempt's `stopped_by`.
- [ ] **L6.** An RSVP: `POST $API/events/$EVENT/rsvp` with `{"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1}`, then poll. Expect `SUCCEEDED`, then plan version 2 with 405 guests, 0 hard violations, and a small `movedCount` (3 offline: the family at two neighbouring tables, T07 and T16). The tables depend on the solved plan. Offline, a 2-second solve gave a different layout with the same score, and the family sat at T07 and T08 with 4 guests moved. Record what AWS gives before the demo.
- [ ] **L7.** `curl -s "$API/events/$EVENT/diff"`: 200, from 1 to 2, five guests added.
- [ ] **L8.** Error paths answer in the documented JSON shape:
  - `GET $API/events/nobody`: 404;
  - `POST .../solve` with `{"attempts": 12}`: 400;
  - an RSVP for a new copy (L3b) that has no plan yet: 409;
  - `GET $API/executions/solve-123`: 400.
- [ ] **L9.** CORS preflight, after F3: `curl -i -X OPTIONS $API/events/$EVENT/solve -H "Origin: $AMPLIFY_ORIGIN" -H 'Access-Control-Request-Method: POST'` answers with `access-control-allow-origin: $AMPLIFY_ORIGIN`. The same with `Origin: https://example.com` gets no `access-control-allow-origin`.
- [ ] **L10.** Throttling: five `POST $API/sessions` in quick succession get at least one 429. That route, like seed, solve and RSVP, allows 1 request a second, in bursts of 2.
- [ ] **L11.** A failed run reads well. Start an RSVP on `$EVENT` that cannot be seated, e.g. `{"party": "Too many wheelchairs", "size": 20, "wheelchair": 20}` (the page's "Try an impossible request" sends 16 wheelchair users). `GET /executions/<id>` shows `FAILED` with a readable `error`, and the latest plan is unchanged.
- [ ] **L12.** Both state machines exist and are wired: `aws stepfunctions describe-state-machine` on `shaadi-solve` and `shaadi-repair` shows type `STANDARD`, and the four Lambda ARNs in each definition are the stack's `shaadi-step-*` functions.
- [ ] **L13.** The Map state runs attempts in parallel. In L4's execution history, the 4 RunAttempt iterations of SolveAttempts overlap in time, and the plan's score is the best attempt's score.
- [ ] **L14.** Payloads stay small. In the histories of L4 and L6, every state's input and output is a few KB at most, far below the 256 KB limit (offline: 1,629 bytes at most, over a solve with 3 attempts and an RSVP with 2). The full plans are only in `shaadi-attempts`.
- [ ] **L15.** The failure path. For L11's execution, `aws stepfunctions describe-execution` shows status `FAILED` with `error` and `cause`; `GET /executions/<id>` shows the cause's readable message, not its JSON; the history ends in WorkflowFailed.
- [ ] **L16.** The attempt function (1,792 MB, 120 s timeout) is fast enough. Solve with `{"attempts": 8, "seconds": 60}`, the API's maximum: every attempt finishes well inside 120 s. Record each attempt's `solve_seconds` and `stopped_by`. On this machine 5 seconds of budget (1,250,000 iterations) took about 0.9 s.

## 4. In the console (you, or Claude with the read-only CLI)

- [ ] **C1.** DynamoDB: 5 tables, all on-demand.
  - For `demo` (seeded in L2): 400 guests, 46 tables, 1 rule and no plan. On AWS the shared event is read-only (L3b), so the runs below are on `$EVENT`.
  - For `$EVENT`: 400 guests (405 after L6), 46 tables, 1 rule, and plans 1 and 2. Every item has `expiresAt`, 7 days after it was written.
  - In `shaadi-attempts`: `attempt-000` to `attempt-003` for L4's solve and `attempt-000` and `attempt-001` for L6's RSVP, under each run's execution id, all with `expiresAt`. There is no `execution` item on AWS: Step Functions keeps the executions, and only the local runner writes that item.
  - TTL is enabled on `expiresAt`.
- [ ] **C2.** Step Functions: the solve execution's graph shows the Map state running 4 attempts in parallel; the failed run from L11 shows which step failed.
- [ ] **C3.** Lambda: every function runs `python3.12` on `arm64` with the planned memory. The CloudWatch logs show no unexpected errors.
- [ ] **C4.** API Gateway: every route is listed, and the CORS and throttling settings match `template.yaml`.
- [ ] **C5.** IAM: each function role has only the table and state machine access the template gives it. The state machine roles can invoke only their four `shaadi-step-*` functions.
- [ ] **C6.** CloudWatch Logs: every function writes to the log group `/shaadi-seating-solver/functions`, kept for 7 days (`FunctionLogs` in `template.yaml`). The lines are JSON, with no guest names, request bodies, headers or credentials. The state machines have no logging configuration; their execution history stays in Step Functions.

## 5. Frontend on Amplify Hosting (you, then Claude)

The build settings are in the repository: `amplify.yml` at the repository root, which Amplify reads when it builds.

| Setting | Value |
|---|---|
| Source | The public GitHub repository, branch `main`. |
| Monorepo | Yes. App root `frontend`. The console then sets `AMPLIFY_MONOREPO_APP_ROOT=frontend`. |
| Build specification | `amplify.yml` from the repository. Keep the detected settings. |
| Node.js | 22. `frontend/.nvmrc` says `22`, and the build runs `nvm install`. `frontend/.npmrc` sets `engine-strict`, so `npm ci` refuses any Node version older than 22.12 (`engines` in `package.json`). |
| Install | `npm ci --cache .npm --prefer-offline`, from the committed `frontend/package-lock.json`. The `.npm` folder is cached between builds. |
| Build | `npm run build`: type-check, then the Vite build. |
| Output | `dist` under the app root, i.e. `frontend/dist`. |
| Environment variable (required) | `VITE_API_URL` = the stack's `ApiUrl` output, e.g. `https://abc123.execute-api.ap-south-1.amazonaws.com`. |
| Environment variables (optional) | `VITE_EVENT_ID` (default `demo`); `VITE_SOLVE_ATTEMPTS` and `VITE_SOLVE_SECONDS` (default 4 attempts of 5 s); `VITE_RSVP_ATTEMPTS` and `VITE_RSVP_SECONDS` (default 2 of 3 s). The API accepts 1 to 8 attempts of 0 to 60 s. |
| Rewrites and redirects | None needed. There is one page, and the event comes from the query string (`?event=...`). |

- Before `npm ci`, `frontend/scripts/check-api-url.mjs` stops the build if `VITE_API_URL` is unset, is not `https://`, or points at the build machine (`localhost`, `127.0.0.1`). A hosted page therefore never calls localhost. A local `npm run build` without the variable still builds: it warns, and the page says "This build has no API address".
- Vite writes `VITE_` variables into the public JavaScript when it builds. After changing one, build again (Redeploy this version). Never put a key or a token in a `VITE_` variable: the frontend has none and needs none.
- Checked on this machine (20 December 2026, Node 22.20.0, npm 10.9.3): `npm ci`, `npm run typecheck` and `npm run build` pass. The check script rejects an unset, `http://`, local or malformed address and accepts an `https://` one. A build without the variable contains no local address, and the built files contain no keys. **Not checked: a build on Amplify itself.**

- [ ] **F1.** In the Amplify console: Create new app, GitHub, this repository, branch `main`. Tick "My app is a monorepo" and enter `frontend`. Check that the build settings shown are the repository's `amplify.yml`.
- [ ] **F2.** Under Hosting, Environment variables, set `VITE_API_URL` to the `ApiUrl` output (section 3). Then build. In the build log, `node --version` prints v22, and the check prints "The page will call the API at https://...".
  - If `nvm install` fails in the build image: under Build settings, Build image settings, add a live package update with Node.js version 22, and delete the `nvm install` line from `amplify.yml`.
- [ ] **F3.** Once the Amplify app exists, set `AllowedOrigin` to its origin. Until then it is `http://localhost:5173`, so the page on its Amplify URL cannot call the API: its browser calls fail CORS. From `backend/`:

  ```sh
  sam deploy --parameter-overrides AllowedOrigin=https://main.<app-id>.amplifyapp.com --save-params
  ```

  Use the exact origin: scheme and host, no path, no trailing slash. The parameter sets both API Gateway's CORS and the functions' `CORS_ALLOW_ORIGIN`. `--save-params` writes the new origin to `samconfig.toml`, so a later plain `sam deploy` does not put `http://localhost:5173` back; check the file and commit it (D4). Then repeat L9 with that origin and with another one.
- [ ] **F4.** On the Amplify URL, the page starts its own demo copy (`POST /sessions`), and a solve and an RSVP work, with no CORS errors in the browser console. Then run the demo of `docs/DEMO_CHECKLIST.md`, Path B, on that URL.

How the public demo is protected (built in Step 10; each still to check on AWS):

- [ ] **CORS.** One exact origin, the `AllowedOrigin` parameter (F3); never `*`. Local runs allow the local UI origins instead (`backend/env.local.json`).
- [ ] **Each visitor works on their own copy.** The stack sets `DEMO_ACCESS=sessions`. The page starts a copy of the sample with `POST /sessions`, under an unguessable id (96 random bits) that expires after 7 days, and remembers it in the page's address. Solves and RSVPs work only on such copies, so visitors cannot change each other's plans or the shared `demo` event (403), and cannot find another visitor's copy unless its link is shared.
- [ ] **Seeding needs IAM.** API Gateway lets `POST /events/{eventId}/seed` through only when it is signed with IAM credentials (L2), and the handler checks again. The page offers no seed or reset on the public demo, only "Start a new demo copy".
- [ ] **Throttling.** 20 requests a second (bursts of 40) per route; seed, sessions, solve and RSVP each 1 a second (bursts of 2). An HTTP API cannot use AWS WAF directly (REST APIs can), so these limits and the budget alert (A4) are what stop abuse. Check them on AWS (C4, L10). Throttling is not authentication.
- [ ] **No secrets in the frontend.** The page calls the API with no key or token, and none must be added to a `VITE_` variable.

## 6. Security and cost (you decide; Claude applies)

- [ ] **S1.** Decided and built in Step 10: the seed route needs IAM (L2), and visitors get their own copies (L3b). Still open: whether to seed the shared `demo` event at all on AWS. The page never uses it on the public demo; it is useful only for the L-checks.
- [ ] **S2.** After the demo, check the costs (Billing, then Cost Explorer) and that the budget alert has not fired.
- [ ] **S3.** After judging, delete the stack with `sam delete --stack-name shaadi-seating-solver --region ap-south-1`. Deleting the tables also deletes their data, so it needs your approval at that time. Then decide about SAM's artifact bucket stack, `aws-sam-cli-managed-default`.

## 6b. Cost protection (reviewed in Step 10)

None of this guarantees zero charges; the budget alert (A4) is what tells you if something runs up a bill.

| Cost driver | Limit in the stack |
|---|---|
| API Gateway | Throttling per route (above). Seed, sessions, solve and RSVP: 1 request a second, bursts of 2. |
| Solver work per run | The API accepts 1 to 8 attempts of 0 to 60 s each (the page asks for 4 of 5 s, and 2 of 3 s for an RSVP). |
| Run time | Each state machine stops after 900 s (`TimeoutSeconds`). The attempt function times out at 120 s, the API functions at 29 s. |
| Lambda concurrency | A run uses at most 8 attempt functions at once (the Map state's `MaxConcurrency`), besides the API calls. Check the account's quota (A5). No reserved concurrency is set. |
| DynamoDB | On-demand (`PAY_PER_REQUEST`): no provisioned capacity to pay for while idle. A plan is about 7.5 KB. |
| Temporary data | Attempts and execution records expire after 7 days (TTL on `expiresAt`), and so does every item of a visitor's copy. The shared `demo` event does not expire. |
| Logs | The functions' log group keeps 7 days. No logging inside the solver's loops: a run writes a few lines per step. |
| Repeated runs | The page disables its buttons while a run is active, so a double click starts one run. A retried plan save is idempotent. The API itself does not refuse a second solve of the same event; the route throttling bounds how often one can start. |

## 7. Demo video: show that it runs on AWS (you)

- [ ] **V1.** The hackathon rules say the video must show AWS. Record:
  - the app on its Amplify URL;
  - a solve, with the Step Functions execution graph and its Map state;
  - the plan versions in DynamoDB;
  - the API Gateway routes;
  - a late RSVP, and its diff.
