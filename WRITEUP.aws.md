# Shaadi Seating Solver

## The problem

Seating a big Indian wedding is a puzzle. Families want to sit together, grandparents need warm tables near the food, wheelchair users can only reach some floors, and the venue is never a simple grid: it has floors, a stage, a dance floor and eating areas. Then, on the day, some guests do not come while others are still asking for a seat. Someone has to decide, fairly and fast, who gets each freed seat, and tell them.

## The build

The page has four tabs. **Venue:** the hosts draw their own venue, up to six floors, with round or long tables, eating areas, a stage, a dance floor and stairs or a lift, by dragging. **Guests:** name, age, the group they came with, and whether they use a wheelchair. **Seating:** one button seats everyone. Groups stay at one table, wheelchair users go only to floors they can reach, and elders get the tables kept for them. **Requests:** the hosts share a link, people ask for a seat and say who they came with, and the hosts see them in priority order: age in points, +30 for a wheelchair user, +25 when their group is already seated (for a freed seat, at that very table), then whoever asked first. When a guest does not come, the seat goes to the first person in line who fits it, and they are told by email; WhatsApp is one tap.

Underneath, a greedy pass seats the hardest groups first and simulated annealing improves the plan. Hard rules are never broken, and an independent validator checks every plan before it is saved.

## Where AWS fits

One AWS SAM template deploys everything to ap-south-1 (Mumbai), as the stack `shaadi-seating-solver`.
AWS Amplify Hosting serves the page at https://main.dlbdqziec6e2c.amplifyapp.com.
An Amazon API Gateway HTTP API accepts only that origin and throttles every route.
Python 3.12 Lambda functions on arm64 serve the routes and run the solver.
"Seat everyone" starts an AWS Step Functions execution whose Map state runs four seeded solver attempts as parallel Lambda invocations and keeps the best: in the execution history all four start in the same millisecond. A seating that cannot be done fails with a readable reason, and the previous plan is kept.
Six on-demand Amazon DynamoDB tables keep the venue, guests, plans and seat requests; every wedding expires after 7 days. Amazon SES emails people their seat once a sender address is verified.
CloudWatch Logs gets JSON lines without guest data, kept for 7 days.
The project's five browser tests pass against the live AWS site: drawing a venue, seating sample guests, giving a freed seat to the first in line, a venue that is too small, and a phone screen. On AWS a solve took about 10 seconds the first time (cold start) and about 1 second after that.

## What was built during the event

All of it, from the first commit on 19 December 2026: the solver, the API, the SAM template, the state machines, the page, the tests and the documents. The first version, for one fixed 400-guest hall, was deployed and checked on AWS on 20 December 2026; the four-tab page replaced it the same day and was deployed and checked again.

## AI tools used

Claude Code (Claude Opus 5.5) wrote part of the code. The Claude chat app (claude.ai) helped choose the project and plan the steps.

## Limitations

The solver is a heuristic with no optimality guarantee. WhatsApp messages are not sent automatically: that needs a WhatsApp Business account. Emails need a sender verified in Amazon SES, and a new AWS account can only email verified addresses until AWS lifts the SES sandbox. There are no accounts: whoever has the hosts' page link can edit the plan, and a wedding is kept for 7 days.
