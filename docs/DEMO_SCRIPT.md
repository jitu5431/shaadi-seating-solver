# Demo script: voiceover and screen actions

> This describes the first version of the page (one fixed hall). The page has since been replaced; see the README.

A 2 minute 35 second voiceover for the Winter Hacks demo video: about 350 words, at about 140 words a minute, with pauses for the clicks. The commands and the screen set-up are in [DEMO_CHECKLIST.md](DEMO_CHECKLIST.md).

**About the numbers.** Every figure below is what the three recorded local runs produced ([DEMO_RESULTS.md](DEMO_RESULTS.md)): score 104, 3 guests moved, 397 unchanged, 99.25% preserved, no elder or wheelchair user moved, no hard violation. Say them only if your recorded run shows the same. The rehearsal (`scripts/demo_run.sh rehearsal`) tells you beforehand; if a number differs, say the number on your screen. For Path B, use the numbers of the run on AWS.

## 0:00 to 0:15: the problem

**Screen:** the page at the top, before any plan.

> A winter wedding: four hundred guests, a cold hall, and two uncles who must not share a table. Dinner is about to start when one more family says yes. Where do they sit, without reshuffling everyone?

## 0:15 to 0:40: the event and its rules

**Screen:** move over the five tiles, then over the hall map: the warm tables by the stage, the draughty ones by the entrance, the black rings of the accessible tables and the dashed step-free route.

> This is Shaadi Seating Solver. Our sample has four hundred guests at forty-six tables. Twenty guests are over seventy, and ten use wheelchairs. A wheelchair takes two seats, and only five tables are step-free. Warm tables are the real problem: the elders' families need sixty-nine warm seats, and there are only sixty. And Uncle Rakesh and Uncle Mahesh must sit apart.

## 0:40 to 1:05: the first plan

**Screen:** click **Generate seating plan**. When it is saved, scroll to the hard rules and the quality tiles. Click the **Uncles apart** badge, then click it again.

> One click. The solver seats the hardest guests first, then improves the plan with simulated annealing, scoring each change incrementally, in four seeded attempts that run in parallel, keeping the best. Everyone is seated, with zero hard violations: no elder in the draught, every wheelchair user at an accessible table, every family together, the uncles apart. The score is 104, matching an independent exact check of this sample.

## 1:05 to 1:45: the late RSVP

**Screen:** in Late RSVP, click **Use an example**, then **Add late RSVP**. When the comparison appears, point at 99.25% and the five tiles, then the list of relocated guests. Click **Show the affected tables on the floor plan**, then **Before RSVP** and **After RSVP**.

> Now the late RSVP: the Sharma family, five people, with a seventy-two-year-old grandmother in a wheelchair. She needs an accessible table, and those are taken by other elders' families, which the solver avoids moving. So the Sharmas sit at two neighbouring tables, and three guests move, each with their whole party. Five unexpected guests were accommodated while preserving 99.25% of the original seating arrangements, without moving any elderly or wheelchair-using guest. Here is before, and after.

## 1:45 to 2:15: AWS

### Path A: local AWS tools

**Screen:** the sam local terminal with the request's JSON log lines, then the third terminal: run `backend/.venv/bin/python scripts/show_local_tables.py demo` and point at plan versions 1 and 2.

> Under the hood is the AWS SAM CLI, running our real Lambda functions in the official Python 3.12 Lambda image, behind an emulated API Gateway, with DynamoDB Local for storage. Here are plan version 1 and version 2: every change is a new version, never an overwrite. The same template deploys to AWS, where a Step Functions Map state runs the solver attempts in parallel.

### Path B: deployed on AWS (Step 12)

**Screen:** the Step Functions execution graph of the solve with its Map state, a Lambda attempt's CloudWatch log, the API Gateway routes, then the `shaadi-plans` items in DynamoDB.

> This runs on AWS. Amplify hosts the page, and API Gateway receives each request. Step Functions runs the workflow: its Map state starts the solver attempts as parallel Lambda functions and keeps the best. DynamoDB stores every plan as a new version: here are version 1 and version 2.

## 2:15 to 2:30: an impossible request

**Screen:** back in the browser, click **Try an impossible request**, which fills in sixteen wheelchair users, then **Add late RSVP**. Point at the red message, then at "plan version 2" still on screen.

> And if a request cannot work, it says why: with these sixteen, the wheelchair users would need fifty-four accessible seats, and the hall has fifty. Nothing is saved, and the plan stays exactly as it was.

## 2:30 to 2:35: close

**Screen:** scroll to the floor plan.

> Shaadi Seating Solver: everyone seated well, even at the last minute.

## Rules for the recording

- Keep it under 3 minutes; this script is about 2:35 with the clicks.
- Path A runs on this computer. Do not say it is deployed on AWS.
- Do not call the plan optimal. Say only what the screen shows.
- Show no credentials, account IDs, tokens, email addresses or invitation links.
