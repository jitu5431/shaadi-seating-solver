# Shaadi Seating Solver

Seats 400 guests at a winter wedding: grandparents away from the draught, room for wheelchairs, two feuding uncles at separate tables, and families kept together. When a family RSVPs at the last minute, it re-plans while moving as few already-seated guests as possible.

Built for **AWS Winter Hacks** (December 2026).

> Work in progress. Setup, architecture, demo video and writeup are still to come.

## Planned stack

- React frontend on AWS Amplify Hosting
- Amazon API Gateway (HTTP API) and AWS Lambda (Python 3.12)
- Amazon DynamoDB (on-demand)
- AWS Step Functions (a Map state runs several solver attempts in parallel)
- AWS SAM, region `ap-south-1`

## Licence

MIT. See [LICENSE](LICENSE).
