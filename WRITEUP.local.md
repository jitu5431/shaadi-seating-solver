# Shaadi Seating Solver

## The problem

A winter wedding: 400 guests, 46 tables, a cold hall. Grandparents must stay out of the draught, wheelchair users need step-free tables, two feuding uncles must sit apart, and families want to stay together. Warm seats are scarce: the elders' families need 69 and there are 60. Then, as dinner starts, a family RSVPs late.

## The build

A greedy pass seats the hardest families first. Simulated annealing then improves the plan, scoring each change only at the tables it touches. Four seeded attempts run in parallel, and the best wins. Hard rules are never broken, and an independent validator checks every plan before it is saved. A late family is kept at one table, or two neighbouring ones, moving at most six seated guests: only whole families without elders or wheelchair users move, in chains if needed. A React page shows the hall, the plan's quality and a before-and-after comparison. On the sample, the plan scores 104, equal to the organiser's independent exact check, and seating the late Sharma family moves just 3 guests (99.25% unchanged).

## Where AWS fits

An AWS SAM template defines the stack for ap-south-1: an API Gateway HTTP API, Python 3.12 Lambda functions, five on-demand DynamoDB tables and two Step Functions state machines, whose Map state is built to run the solver attempts as parallel Lambda invocations. Today the SAM CLI runs the real Lambda handlers (`sam local start-api`) against DynamoDB Local, and the whole demo works end to end. The state machines are validated offline: asl-validator, a step-by-step test with the real handlers, and Step Functions Local with mocked responses. The stack is ready to deploy with `sam deploy`.

## What was built during the event

All of it, from the first commit on 19 December 2026: the solver, the late-RSVP repair, the API, the SAM template, the state machines, the React page, the tests and the documents.

## AI tools used

Claude Code (Claude Opus 5.5) wrote part of the code. The Claude chat app (claude.ai) helped me choose the project and plan the steps.

## Limitations

It does not run on AWS itself yet: every figure here was measured on my computer. The solver is a heuristic with no optimality guarantee, and the 104 benchmark exists only for the sample. One venue model, the built-in sample only, no sign-in.
