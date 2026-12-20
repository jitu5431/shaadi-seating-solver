# Local AWS tools: terminal output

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
