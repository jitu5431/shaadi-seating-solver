# AWS handoff checklist

The project is built and tested offline (see "Offline mode" in `CLAUDE.md`). This file lists every check that only real AWS can answer, so the AWS step goes quickly once the keys arrive.

**Status: nothing has been deployed or tested on AWS yet.** Every AWS box below is unticked. Tick a box only after the check has passed on AWS, and commit the change. Section 0 is offline work: a tick there means done and tested on this machine.

Who does each item:

- **(you)**: a manual step for you, in the AWS console or your terminal.
- **(Claude)**: Claude runs it, but only after you say so. Anything that creates or deletes AWS resources also needs your explicit approval first.

## What the offline tests already cover, and what still needs AWS

| Area | Checked offline | Still needs real AWS |
|---|---|---|
| DynamoDB storage | `DynamoStore` passes the store contract tests on moto and on DynamoDB Local 3.3.2: paging, conditional plan versions, the RSVP transaction (plan and new guests together), TTL on attempts and executions. A test keeps the table definitions identical to `template.yaml`. | Real error codes for a lost conditional write or transaction, reserved words, TTL deletion, latency. A plan record is about 7.5 KB, far below the 400 KB item limit. |
| Step Functions | `StepFunctionsRunner` passes on moto (start, describe, stop) and on a stub client (every end state, error parsing). Both state machines pass asl-validator. A test runs both definitions, state by state, with the real step handlers on the sample, and checks that their states match the local runner's steps. The solve state machine runs in Step Functions Local with mocked Lambda responses, including its failure path. | The state machines on AWS: the Lambda invocations, the Map state's parallelism, payload sizes and the error text from a failing step (L12 to L16). |
| API handlers | 95 handler tests with API Gateway v2 event fixtures. The examples in `docs/api.md` run as contract tests. `sam local start-api` runs the real handlers in the Lambda Python 3.12 arm64 image against DynamoDB Local, and the end-to-end HTTP test passes through it. | The real API Gateway in front of them: routes, CORS, throttling, payload limits. In sam local the API functions run the workflow themselves (`WORKFLOW_BACKEND=local`), so starting a real state machine is checked only on AWS. |
| Template | cfn-lint 1.64.0, `sam validate --lint` and `sam build` pass offline. | `sam deploy`, IAM permissions, quotas. |
| Solver | 400-guest sample, 4 attempts of 5 s in parallel: total soft penalty 104 (gap 0) on this machine. | Speed on Lambda (arm64): an attempt that runs out of time stops with `stopped_by: "time"` and may score worse. |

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

What the local runs do not show, and why:

- **sam local does not start the state machines.** `backend/env.local.json` sets `WORKFLOW_BACKEND=local`, so the API functions run the four workflow steps themselves. On AWS they start the real state machines (L12 to L16).
- **Step Functions Local ran with mocked Lambda responses.** `mocks` recorded them by running the real steps on the sample, but no Lambda code ran inside Step Functions Local, so the Map state's parallelism is not shown there.
- **Step Functions Local reads only the older Map field names.** Its last image (May 2024) rejects `ItemProcessor` and `ItemSelector` as a syntax error. `stepfunctions_local.py` renames them to `Iterator` and `Parameters` for the local run only. The repo keeps the current names, which AWS reads and asl-validator accepts.
- **Step Functions Local's DescribeExecution leaves out `error` and `cause`.** `StepFunctionsRunner` then reads them from the execution's last history event. On AWS, DescribeExecution should include them (L15).

## 1. Account and sign-in (you)

- [ ] **A1.** Turn on MFA for the root user. Then stop using root.
- [ ] **A2.** Create the IAM user `shaadi-deployer` with console access, which `aws login` needs. Attach these policies:
  - [ ] `shaadi-deployer-deploy`: a customer-managed policy made from `docs/iam/shaadi-deployer-policy.json`, with `ACCOUNT_ID` replaced by your 12-digit account ID (8 places). It covers the current template, the state machines included.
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
- [ ] **D3.** `sam deploy --guided`, answering:
  - stack `shaadi-seating-solver`, region `ap-south-1`;
  - confirm changes before deploy: **y**;
  - allow SAM CLI to create IAM roles: **y**;
  - disable rollback: **n**;
  - "*Function has no authentication. Is this okay?*": **y**, once per public route;
  - save the arguments to `samconfig.toml`: **y**.
- [ ] **D4.** Read `samconfig.toml` to make sure it holds no secrets, then commit it.
- [ ] **D5.** Note the `ApiUrl` output. The checks below use `API=<that URL>`.

## 3. The live API and its state machines (Claude)

- [ ] **L1.** `curl -s $API/health`: 200, with `"store": "dynamodb"` and `"workflow": "aws"`.
- [ ] **L2.** `curl -s -X POST $API/events/demo/seed`: 200, with counts of 400 guests, 110 parties, 46 tables, 1 rule, 410 seat-equivalents needed and 460 seats.
- [ ] **L3.** `curl -s $API/events/demo`: 200, and the event equals `data/sample_event.json` (compare with `Event.from_dict`).
- [ ] **L4.** `curl -s -X POST $API/events/demo/solve -H 'content-type: application/json' -d '{"attempts": 4, "seconds": 5, "seed": 1}'`: 202. Then poll `GET $API/executions/<id>` until it shows `SUCCEEDED`. `result.attempts` has 4 entries. Note how long it took (cold and warm) for the demo.
- [ ] **L5.** `curl -s $API/events/demo/plans/latest`: version 1, with `metrics.hard_violations` 0. Record the actual score and its gap to 104, and each attempt's `stopped_by`.
- [ ] **L6.** An RSVP: `POST $API/events/demo/rsvp` with `{"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1}`, then poll. Expect `SUCCEEDED`, then plan version 2 with 405 guests, 0 hard violations, and a small `movedCount` (3 offline: the family at two neighbouring tables, T07 and T16). The tables depend on the solved plan. Offline, a 2-second solve gave a different layout with the same score, and the family sat at T07 and T08 with 4 guests moved. Record what AWS gives before the demo.
- [ ] **L7.** `curl -s "$API/events/demo/diff"`: 200, from 1 to 2, five guests added.
- [ ] **L8.** Error paths answer in the documented JSON shape:
  - `GET $API/events/nobody`: 404;
  - `POST .../solve` with `{"attempts": 12}`: 400;
  - an RSVP for an event that is seeded but not solved: 409;
  - `GET $API/executions/solve-123`: 400.
- [ ] **L9.** CORS preflight: `curl -i -X OPTIONS $API/events/demo/solve -H 'Origin: https://example.com' -H 'Access-Control-Request-Method: POST'` answers with `access-control-allow-origin`.
- [ ] **L10.** Throttling: five seeds in quick succession get at least one 429. The seed route allows 1 request a second, in bursts of 2.
- [ ] **L11.** A failed run reads well. Start an RSVP that cannot be seated, e.g. `{"party": "Too many wheelchairs", "size": 20, "wheelchair": 20}`. `GET /executions/<id>` shows `FAILED` with a readable `error`, and the latest plan is unchanged.
- [ ] **L12.** Both state machines exist and are wired: `aws stepfunctions describe-state-machine` on `shaadi-solve` and `shaadi-repair` shows type `STANDARD`, and the four Lambda ARNs in each definition are the stack's `shaadi-step-*` functions.
- [ ] **L13.** The Map state runs attempts in parallel. In L4's execution history, the 4 RunAttempt iterations of SolveAttempts overlap in time, and the plan's score is the best attempt's score.
- [ ] **L14.** Payloads stay small. In the histories of L4 and L6, every state's input and output is a few KB at most, far below the 256 KB limit (offline: 1,629 bytes at most, over a solve with 3 attempts and an RSVP with 2). The full plans are only in `shaadi-attempts`.
- [ ] **L15.** The failure path. For L11's execution, `aws stepfunctions describe-execution` shows status `FAILED` with `error` and `cause`; `GET /executions/<id>` shows the cause's readable message, not its JSON; the history ends in WorkflowFailed.
- [ ] **L16.** The attempt function (1,792 MB, 120 s timeout) is fast enough. Solve with `{"attempts": 8, "seconds": 60}`, the API's maximum: every attempt finishes well inside 120 s. Record each attempt's `solve_seconds` and `stopped_by`. On this machine 5 seconds of budget (1,250,000 iterations) took about 0.9 s.

## 4. In the console (you, or Claude with the read-only CLI)

- [ ] **C1.** DynamoDB: 5 tables, all on-demand.
  - For `demo`: 400 guests (405 after L6), 46 tables, 1 rule, and plans 1 and 2.
  - In `shaadi-attempts`: items `attempt-000` to `attempt-003`, and an `execution` item for each run, all with `expiresAt`.
  - TTL is enabled on `expiresAt`.
- [ ] **C2.** Step Functions: the solve execution's graph shows the Map state running 4 attempts in parallel; the failed run from L11 shows which step failed.
- [ ] **C3.** Lambda: every function runs `python3.12` on `arm64` with the planned memory. The CloudWatch logs show no unexpected errors.
- [ ] **C4.** API Gateway: every route is listed, and the CORS and throttling settings match `template.yaml`.
- [ ] **C5.** IAM: each function role has only the table and state machine access the template gives it. The state machine roles can invoke only their four `shaadi-step-*` functions.
- [ ] **C6.** CloudWatch Logs: the template does not set log retention, so logs never expire. Decide on a retention period (e.g. 7 days) and add it to the template.

## 5. Frontend on Amplify Hosting (you, then Claude)

- [ ] **F1.** In the Amplify console, connect the GitHub repo with app root `frontend/` (build: `npm ci` then `npm run build`; output: `dist`; Node 22). Set the environment variable `VITE_API_URL` to the stack's `ApiUrl` output. Vite builds it into the page, so redeploy after changing it. See `frontend/README.md`.
- [ ] **F2.** Deploy. On the Amplify URL, seed, solve and an RSVP all work, with no CORS errors in the browser console.
- [ ] **F3.** Limit CORS to the Amplify domain: set `AllowOrigins` in `template.yaml` and `CORS_ALLOW_ORIGIN` for the functions. Redeploy and repeat L9 with that origin and with another one.

## 6. Security and cost (you decide; Claude applies)

- [ ] **S1.** The seed route is public, and it resets any event's guests and plans. Decide: keep it throttled as it is, allow only the `demo` event in the deployed stack, or remove the route after seeding.
- [ ] **S2.** After the demo, check the costs (Billing, then Cost Explorer) and that the budget alert has not fired.
- [ ] **S3.** After judging, delete the stack with `sam delete --stack-name shaadi-seating-solver --region ap-south-1`. Deleting the tables also deletes their data, so it needs your approval at that time. Then decide about SAM's artifact bucket stack, `aws-sam-cli-managed-default`.

## 7. Demo video: show that it runs on AWS (you)

- [ ] **V1.** The hackathon rules say the video must show AWS. Record:
  - the app on its Amplify URL;
  - a solve, with the Step Functions execution graph and its Map state;
  - the plan versions in DynamoDB;
  - the API Gateway routes;
  - a late RSVP, and its diff.
