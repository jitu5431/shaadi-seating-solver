# Shaadi Seating Solver

## The problem

A winter wedding: 400 guests, 46 tables, a cold hall. Grandparents must stay out of the draught, wheelchair users need step-free tables, two feuding uncles must sit apart, and families want to stay together. Warm seats are scarce: the elders' families need 69 and there are 60. Then, as dinner starts, a family RSVPs late.

## The build

A greedy pass seats the hardest families first. Simulated annealing then improves the plan, scoring each change only at the tables it touches. Hard rules are never broken, and an independent validator checks every plan before it is saved. A late family is kept at one table, or two neighbouring ones, moving at most six seated guests: only whole families without elders or wheelchair users move, in chains if needed. A React page shows the hall, the plan's quality and a before-and-after comparison. On AWS, the sample's plan scores 104, equal to the organiser's independent exact check, and seating the late Sharma family moves 3 guests (99.25% unchanged).

## Where AWS fits

One AWS SAM template deploys the backend to ap-south-1 (Mumbai), as the stack `shaadi-seating-solver`.
AWS Amplify Hosting serves the page at https://main.dlbdqziec6e2c.amplifyapp.com (built from this repository and uploaded as a manual deployment).
Its Amazon API Gateway HTTP API accepts only that origin, throttles every route and requires IAM signatures for seeding: an unsigned seed gets 403, another origin gets no CORS header, and bursts of new copies get 429.
Python 3.12 Lambda functions on arm64 serve the routes and run the workflow steps.
Each solve starts an AWS Step Functions execution whose Map state runs four seeded solver attempts as parallel Lambda invocations and keeps the best: in the execution history all four iterations start in the same millisecond.
From the click to a finished plan took about 4 seconds warm and 13 seconds cold, and each attempt ran for about 1.4 to 1.8 seconds on Lambda.
Five on-demand DynamoDB tables keep every plan version, and CloudWatch Logs gets JSON lines without guest data, kept for 7 days.

## What was built during the event

All of it, from the first commit on 19 December 2026: the solver, the late-RSVP repair, the API, the SAM template, the state machines, the React page, the tests and the documents. The stack was deployed on 20 December 2026. Deploying found one bug that local tests could not: two read routes lacked an IAM permission. It was fixed the same day, with a regression test.

## AI tools used

Claude Code (Claude Opus 5.5) wrote part of the code. The Claude chat app (claude.ai) helped me choose the project and plan the steps.

## Limitations

The solver is a heuristic with no optimality guarantee, and the 104 benchmark exists only for the sample. A cold start adds about 9 seconds to the first solve. One venue model, the built-in sample only, no sign-in.
