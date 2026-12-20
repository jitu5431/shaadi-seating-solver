# AWS handoff checklist

The project is built and tested offline (see "Offline mode" in `CLAUDE.md`). This file lists every check that only real AWS can answer, so the AWS step goes quickly once the keys arrive.

**Status: nothing has been deployed or tested on AWS yet.** Every box below is unticked. Tick a box only after the check has passed on AWS, and commit the change.

Who does each item:

- **(you)**: a manual step for you, in the AWS console or your terminal.
- **(Claude)**: Claude runs it, but only after you say so. Anything that creates or deletes AWS resources also needs your explicit approval first.

## What the offline tests already cover, and what still needs AWS

| Area | Checked offline | Still needs real AWS |
|---|---|---|
| DynamoDB storage | `DynamoStore` passes the store contract tests on moto: paging, conditional plan versions, the RSVP transaction (plan and new guests together), TTL on attempts and executions. A test keeps the table definitions identical to `template.yaml`. | Real error codes for a lost conditional write or transaction, reserved words, TTL deletion, latency. A plan record is about 7.5 KB, far below the 400 KB item limit. |
| Step Functions | `StepFunctionsRunner` passes on moto (start, describe, stop) and on a stub client (every end state, error parsing). | The state machines themselves (not built yet), the Map state's parallelism, and the error text from a failing Lambda step. |
| API handlers | 95 handler tests with API Gateway v2 event fixtures. The examples in `docs/api.md` run as contract tests. | The real API Gateway in front of them: routes, CORS, throttling, payload limits. |
| Template | `sam validate --lint` passes, run offline. | `sam build` and `sam deploy`, IAM permissions, quotas. |
| Solver | 400-guest sample, 4 attempts of 5 s in parallel: total soft penalty 104 (gap 0) on this machine. | Speed on Lambda (arm64): an attempt that runs out of time stops with `stopped_by: "time"` and may score worse. |

## 0. Offline work still to finish before deploying

These are not AWS checks, but the deploy depends on them:

- [ ] **W1.** State machines (Amazon States Language) for solve and RSVP: prepare, then a Map state over the attempts, then pick the best, then save. Each step catches its errors, so a failed run reports the step's message (`WorkflowError`).
- [ ] **W2.** Lambda handlers that wrap the steps in `backend/src/shaadi/workflow.py` (prepare, attempt, pick and save).
- [ ] **W3.** `template.yaml`:
  - the two state machines and the step functions;
  - the new routes: `GET /health`, `POST /events/{eventId}/solve`, `GET /executions/{executionId}`, `POST /events/{eventId}/rsvp` and `GET /events/{eventId}/diff`;
  - for the API functions: `WORKFLOW_BACKEND=aws`, `SOLVE_STATE_MACHINE_ARN` and `RSVP_STATE_MACHINE_ARN`, and permission for `states:StartExecution` and `states:DescribeExecution`.
- [ ] **W4.** Extend `docs/iam/shaadi-deployer-policy.json` for Step Functions: `states:*StateMachine*` and tagging on `arn:aws:states:ap-south-1:ACCOUNT_ID:stateMachine:shaadi-*`, plus the state machine's role.
- [ ] **W5.** Run the template locally where possible: `sam build`, then `sam local start-api` with DynamoDB Local (`docker run -p 8000:8000 amazon/dynamodb-local`).

## 1. Account and sign-in (you)

- [ ] **A1.** Turn on MFA for the root user. Then stop using root.
- [ ] **A2.** Create the IAM user `shaadi-deployer` with console access, which `aws login` needs. Attach these policies:
  - [ ] `shaadi-deployer-deploy`: a customer-managed policy made from `docs/iam/shaadi-deployer-policy.json`, with `ACCOUNT_ID` replaced by your 12-digit account ID (7 places). It covers the current template; extend it first (W4).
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

- [ ] **D1.** `sam validate --lint`. This already passes offline; run it again after W3.
- [ ] **D2.** `sam build`.
- [ ] **D3.** `sam deploy --guided`, answering:
  - stack `shaadi-seating-solver`, region `ap-south-1`;
  - confirm changes before deploy: **y**;
  - allow SAM CLI to create IAM roles: **y**;
  - disable rollback: **n**;
  - "*Function has no authentication. Is this okay?*": **y**, once per public route;
  - save the arguments to `samconfig.toml`: **y**.
- [ ] **D4.** Read `samconfig.toml` to make sure it holds no secrets, then commit it.
- [ ] **D5.** Note the `ApiUrl` output. The checks below use `API=<that URL>`.

## 3. The live API (Claude)

- [ ] **L1.** `curl -s $API/health`: 200, with `"store": "dynamodb"` and `"workflow": "aws"`.
- [ ] **L2.** `curl -s -X POST $API/events/demo/seed`: 200, with counts of 400 guests, 110 parties, 46 tables, 1 rule, 410 seat-equivalents needed and 460 seats.
- [ ] **L3.** `curl -s $API/events/demo`: 200, and the event equals `data/sample_event.json` (compare with `Event.from_dict`).
- [ ] **L4.** `curl -s -X POST $API/events/demo/solve -H 'content-type: application/json' -d '{"attempts": 4, "seconds": 5, "seed": 1}'`: 202. Then poll `GET $API/executions/<id>` until it shows `SUCCEEDED`. `result.attempts` has 4 entries. Note how long it took (cold and warm) for the demo.
- [ ] **L5.** `curl -s $API/events/demo/plans/latest`: version 1, with `metrics.hard_violations` 0. Record the actual score and its gap to 104, and each attempt's `stopped_by`.
- [ ] **L6.** An RSVP: `POST $API/events/demo/rsvp` with `{"party": "Sharma family", "size": 5, "ages": [72, 45, 43, 12, 9], "wheelchair": 1}`, then poll. Expect `SUCCEEDED`, then plan version 2 with 405 guests, 0 hard violations, and a small `movedCount` (3 offline: the family at two neighbouring tables, T07 and T16).
- [ ] **L7.** `curl -s "$API/events/demo/diff"`: 200, from 1 to 2, five guests added.
- [ ] **L8.** Error paths answer in the documented JSON shape:
  - `GET $API/events/nobody`: 404;
  - `POST .../solve` with `{"attempts": 12}`: 400;
  - an RSVP for an event that is seeded but not solved: 409;
  - `GET $API/executions/solve-123`: 400.
- [ ] **L9.** CORS preflight: `curl -i -X OPTIONS $API/events/demo/solve -H 'Origin: https://example.com' -H 'Access-Control-Request-Method: POST'` answers with `access-control-allow-origin`.
- [ ] **L10.** Throttling: five seeds in quick succession get at least one 429. The seed route allows 1 request a second, in bursts of 2.
- [ ] **L11.** A failed run reads well. Start an RSVP that cannot be seated, e.g. `{"party": "Too many wheelchairs", "size": 20, "wheelchair": 20}`. `GET /executions/<id>` shows `FAILED` with a readable `error`, and the latest plan is unchanged.

## 4. In the console (you, or Claude with the read-only CLI)

- [ ] **C1.** DynamoDB: 5 tables, all on-demand.
  - For `demo`: 400 guests (405 after L6), 46 tables, 1 rule, and plans 1 and 2.
  - In `shaadi-attempts`: items `attempt-000` to `attempt-003`, and an `execution` item for each run, all with `expiresAt`.
  - TTL is enabled on `expiresAt`.
- [ ] **C2.** Step Functions: the solve execution's graph shows the Map state running 4 attempts in parallel; the failed run from L11 shows which step failed.
- [ ] **C3.** Lambda: every function runs `python3.12` on `arm64` with the planned memory. The CloudWatch logs show no unexpected errors.
- [ ] **C4.** API Gateway: every route is listed, and the CORS and throttling settings match `template.yaml`.
- [ ] **C5.** IAM: each function role has only the table and state machine access the template gives it.
- [ ] **C6.** CloudWatch Logs: the template does not set log retention, so logs never expire. Decide on a retention period (e.g. 7 days) and add it to the template.

## 5. Frontend on Amplify Hosting (you, then Claude)

- [ ] **F1.** In the Amplify console, connect the GitHub repo with app root `frontend/`, and set the API base URL environment variable to `ApiUrl`. The variable's name is fixed when the frontend is built.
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
