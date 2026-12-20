# Demo material: terminal output and screenshots

## Local AWS tools: terminal output

Terminal output of each local AWS tool running on the development machine (20 December 2026, offline). They are material for the demo video. None of these runs called AWS: every tool ran on this machine or in Docker, with dummy credentials. Home-folder paths are shortened to `~`.

| File | What it shows |
|---|---|
| `01-validate-infra.txt` | `scripts/validate_infra.sh`: cfn-lint, `sam validate --lint` and asl-validator, all clean. |
| `02-dynamodb-local-up.txt` | `scripts/local_aws_up.sh`: DynamoDB Local in Docker, with the five tables created. |
| `03-integration-tests-dynamodb-local.txt` | The test suite with `AWS_ENDPOINT_URL` set to DynamoDB Local. |
| `04-sam-local-start-api.txt` | `scripts/sam_local_api.sh`: SAM CLI serving the API, each request run by the real Lambda handler in the Lambda Python 3.12 arm64 image. |
| `05-e2e-through-sam-local.txt` | The end-to-end HTTP test through sam local: seed, solve (total soft penalty 104), then a late family of five seated at two neighbouring tables with 3 guests moved. |
| `06-dynamodb-local-items.txt` | `scripts/show_local_tables.py`: the items that run left in DynamoDB Local (guests, tables, rules, plans 1 and 2, attempts). |
| `07-stepfunctions-local.txt` | `scripts/stepfunctions_local.py`: the solve state machine in Step Functions Local with mocked Lambda responses, a run that succeeds and one that fails with a readable error. |
| `08-sample-event-in-dynamodb-local.txt` | The sample event seeded through the API in sam local, then read straight from DynamoDB Local with the AWS CLI (`--endpoint-url http://localhost:8000`): 400 guests, 46 tables, 1 rule, the same as `data/sample_event.json`. |

How to run them again, and what they do not show, is in `docs/AWS_HANDOFF.md` ("What ran on this machine").

## Web UI (`frontend/`)

Screenshots of the web UI in Chromium, taken by `frontend/e2e/screenshots.spec.ts` (`SCREENSHOTS=1 npx playwright test screenshots`) against the real local API, in memory and without AWS. The event is the synthetic 400-guest sample, under the name `winter-wedding`. Desktop images are 1440 pixels wide; the phone image is 390 by 844 at 2x.

| File | What it shows |
|---|---|
| `frontend/01-dashboard.png` | The first view, before any plan: what the tool does, the event in numbers, and **Generate seating plan**. |
| `frontend/02-generated-plan.png` | A generated plan: the run's steps with measured times, the parallel attempts, the hard rules, and the quality tiles with the sample benchmark (104, gap 0). |
| `frontend/03-floor-plan.png` | The floor plan: the to-scale overview with the step-free route, the legend, and the table cards from the stage to the main entrance. |
| `frontend/04-guest-search.png` | Guest search: "uncle" finds both uncles, each with their table. |
| `frontend/05-family-highlight.png` | An elder's family highlighted across the hall, the others dimmed, with the family and table explained in words. |
| `frontend/06-late-rsvp.png` | The late RSVP form, the run, and the result for the Sharma family. |
| `frontend/07-seating-preservation.png` | What the late RSVP preserved: 99.25% of existing guests kept their table, +5 new, 397 unchanged, 3 relocated, 0 protected guests moved, 0 hard violations, and the moved guests' old and new tables. Computed from the API's diff. |
| `frontend/08-before-after.png` | After RSVP on the floor plan, affected tables only: the tables guests moved from and to, with the moved and new guests highlighted. |
| `frontend/09-infeasible-request.png` | A party of 16 wheelchair users that cannot be seated: the API's reason, and "Nothing was saved: the previous plan is unchanged." |
| `frontend/10-mobile-view.png` | The late RSVP result on a phone. |
