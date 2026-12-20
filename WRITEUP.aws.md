# Shaadi Seating Solver

> **For after Step 12 (the AWS deployment). Not true yet.** Each `[TODO Step 12: ...]` marks a sentence that depends on the live deployment. Fill in the measured value, or delete the sentence if AWS did not confirm it. Then delete every marker and this note before submitting. Until then, submit `WRITEUP.local.md`.

## The problem

A winter wedding: 400 guests, 46 tables, a cold hall. Grandparents must stay out of the draught, wheelchair users need step-free tables, two feuding uncles must sit apart, and families want to stay together. Warm seats are scarce: the elders' families need 69 and there are 60. Then, as dinner starts, a family RSVPs late.

## The build

A greedy pass seats the hardest families first. Simulated annealing then improves the plan, scoring each change only at the tables it touches. Hard rules are never broken, and an independent validator checks every plan before it is saved. A late family is kept at one table, or two neighbouring ones, moving at most six seated guests: only whole families without elders or wheelchair users move, in chains if needed. A React page shows the hall, the plan's quality and a before-and-after comparison. On AWS, the sample's plan scores [TODO Step 12: score from the AWS run] (the organiser's independent exact check: 104), and seating the late Sharma family moves [TODO Step 12: guests moved] guests.

## Where AWS fits

One AWS SAM template deploys the backend to ap-south-1 (Mumbai). [TODO Step 12: confirm that sam deploy succeeded]
AWS Amplify Hosting serves the page at [TODO Step 12: Amplify URL].
Its Amazon API Gateway HTTP API accepts only that origin, throttles every route and requires IAM signatures for seeding. [TODO Step 12: confirm AWS_HANDOFF L2, L9 and L10]
Python 3.12 Lambda functions on arm64 serve the routes and run the workflow steps. [TODO Step 12: confirm C3]
Each solve starts an AWS Step Functions execution whose Map state runs four seeded solver attempts as parallel Lambda invocations and keeps the best. [TODO Step 12: confirm the overlap in the execution history, L13]
From the click to the plan on screen took [TODO Step 12: measured seconds, warm and cold], and each attempt ran for [TODO Step 12: Lambda duration] on Lambda.
Five on-demand DynamoDB tables keep every plan version, and CloudWatch Logs gets JSON lines without guest data. [TODO Step 12: confirm C1 and C6]

## What was built during the event

All of it, from the first commit on 19 December 2026: the solver, the late-RSVP repair, the API, the SAM template, the state machines, the React page, the tests and the documents. The stack was deployed on [TODO Step 12: date of the deployment].

## AI tools used

Claude Code (Claude Opus 5.5) wrote part of the code. The Claude chat app (claude.ai) helped me choose the project and plan the steps.

## Limitations

The solver is a heuristic with no optimality guarantee, and the 104 benchmark exists only for the sample. A cold start adds [TODO Step 12: measured seconds] to the first solve. One venue model, the built-in sample only, no sign-in.
