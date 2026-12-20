# Shaadi Seating Solver

[![CI](https://github.com/jitu5431/shaadi-seating-solver/actions/workflows/ci.yml/badge.svg)](https://github.com/jitu5431/shaadi-seating-solver/actions/workflows/ci.yml)

Seats 400 guests at a winter wedding: grandparents away from the draught, room for wheelchairs, two feuding uncles at separate tables, and families kept together. When a family RSVPs at the last minute, it re-plans while moving as few already-seated guests as possible.

Built for **AWS Winter Hacks** (December 2026).

> Work in progress. Setup, architecture, demo video and writeup are still to come.

## Planned stack

- React frontend on AWS Amplify Hosting
- Amazon API Gateway (HTTP API) and AWS Lambda (Python 3.12)
- Amazon DynamoDB (on-demand)
- AWS Step Functions (a Map state runs several solver attempts in parallel)
- AWS SAM, region `ap-south-1`

## Tests

One command runs every check, as CI does on every push:

```sh
scripts/test_all.sh
```

It runs the backend unit tests and the integration tests (in-memory store, and DynamoDB and Step Functions on moto), each with a coverage minimum of 85%, then validates the SAM template and both state machines, runs the frontend tests and build, and finally the end-to-end tests in Chromium against the local API. Nothing calls AWS. What it needs, and the list of regression tests, are in [docs/testing.md](docs/testing.md).

## Licence

MIT. See [LICENSE](LICENSE).
