# Submission

The fields for the Winter Hacks submission form, and the hackathon's requirements with the status of each. Open the form yourself, from the Winter Hacks page; this file holds no link to it.

**Status:** the project runs end to end locally on the AWS SAM CLI and DynamoDB Local. AWS deployment: pending (Step 12). Until it is done, submit the local texts below; after it, switch to the AWS versions.

## Form fields

| Field | Value |
|---|---|
| Project name | Shaadi Seating Solver |
| Repository URL | https://github.com/jitu5431/shaadi-seating-solver |
| Demo video URL | **Pending:** the YouTube link (public or unlisted), once the video is recorded. |
| One-line description (true today) | Seats 400 winter-wedding guests (elders warm, wheelchairs at step-free tables, feuding uncles apart, families together) and re-seats a late RSVP moving few guests; an AWS SAM stack, running locally on the SAM CLI and DynamoDB Local. |
| One-line description (after Step 12) | Seats 400 winter-wedding guests (elders warm, wheelchairs at step-free tables, feuding uncles apart, families together) and re-seats a late RSVP moving few guests, on AWS Lambda, Step Functions, DynamoDB, API Gateway and Amplify. [TODO Step 12: use only once each of these runs on AWS] |
| Writeup | Today: the text below, from [WRITEUP.local.md](../WRITEUP.local.md). After Step 12: [WRITEUP.aws.md](../WRITEUP.aws.md), once every `[TODO Step 12: ...]` in it is filled in or deleted, together with its note. |

### Writeup text (true today)

Copied from `WRITEUP.local.md`. If the two ever differ, the file wins.

```markdown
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
```

## Requirements checklist

Checked on 20 December 2026.

| Requirement | Status | Evidence, or what is left |
|---|---|---|
| New work only: everything built during the event | Met | The first commit, on 19 December 2026, adds only a `.gitignore`; everything else came after it. Nothing was forked or imported from another repository. |
| Commit history matches the event dates, 17 to 20 December 2026 | Met so far | `git log` shows every commit dated 19 or 20 December 2026. History is never rewritten or backdated. |
| No copied code without credit and a licence that allows its use | Met | [CREDITS.md](CREDITS.md): every dependency with its licence, checked against the installed metadata; the UI was written fresh, and no code was copied from the aero-ease repositories or any other project. |
| The GitHub repository is public | Met | `gh repo view` reports `PUBLIC`. |
| The project uses AWS | **Partly: AWS services pending** | Used today: the AWS SAM template, the SAM CLI (`sam local start-api` runs the real Lambda handlers) and DynamoDB Local. Lambda, API Gateway, Step Functions, DynamoDB, CloudWatch Logs and Amplify Hosting are pending until deployed (Step 12, [AWS_HANDOFF.md](AWS_HANDOFF.md)). |
| **The demo video shows AWS tools or services** | **Pending** | The rules say a feature that appears only in the writeup does not count: AWS must be visible in the video. After Step 12, record Path B of [DEMO_CHECKLIST.md](DEMO_CHECKLIST.md): the Amplify URL, API Gateway, the Step Functions graph with its Map state, the Lambda logs and the DynamoDB items. Path A (the SAM CLI and DynamoDB Local) is the fallback, and must never be called deployed. |
| The writeup covers the problem, the build and where AWS fits | Met (local version) | `WRITEUP.local.md` (368 words, not counting its headings). `WRITEUP.aws.md` is ready for after Step 12. |
| The writeup lists the AI tools used | Met | Both writeups and the README: Claude Code (Claude Opus 5.5) wrote part of the code; the Claude chat app (claude.ai) helped choose the project and plan the steps. |
| The demo video is under 3 minutes, on YouTube, public or unlisted | **Pending** | Not recorded yet. The plan runs 2:35 ([DEMO_SCRIPT.md](DEMO_SCRIPT.md)). After uploading, open the link in a private window, signed out, and check that it plays. |
| Student verification on AWS Builder Center | **Pending (you)** | A manual step on your AWS Builder Center profile. The repository cannot show it. |
| One submission per team, through the form linked from the Winter Hacks page | **Pending (you)** | Submit once. |
| Deadline: midnight IST at the end of 20 December 2026 | **Pending** | Submit well before 23:59 IST on 20 December 2026. |

## Before you submit

- [ ] The video is under 3:00 and shows AWS itself (Path B), or, if the deployment could not be finished, Path A, described honestly as running locally.
- [ ] Nothing in the video shows a credential, an account ID, an email address or an invitation link.
- [ ] The YouTube link plays in a private window, signed out.
- [ ] The writeup in the form matches the video: `WRITEUP.local.md` for Path A, or `WRITEUP.aws.md` with no `TODO` left (`grep -n TODO WRITEUP.aws.md` prints nothing) for Path B.
- [ ] The README's Status section matches what was deployed and tested.
- [ ] The last commit is pushed, and CI is green on it.
