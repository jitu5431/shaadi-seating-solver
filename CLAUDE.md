# CLAUDE.md: Shaadi Seating Solver

Guidance for Claude Code, and for anyone else, working in this repository.

## Project

Shaadi Seating Solver is being built for the AWS Winter Hacks hackathon. **Deadline: midnight IST, 20 December 2026.**

It seats 400 guests at a winter wedding:

- Grandparents sit away from the draught.
- Wheelchair users get space at their table.
- Two uncles sit at separate tables.
- Families stay together.
- Warm tables are scarce, so elders get them first.
- A family that RSVPs late is added with as few already-seated guests moved as possible.

## Hackathon rules

Breaking any of these can disqualify the entry.

- **New work only.** Everything here is built during the event.
- **Commit history must match the event dates, 17 to 20 December 2026.**
- **No copied code without credit and a licence that allows its use.** Do not fork or copy other repositories.
- **The GitHub repo must be public.**
- **The project must use AWS, and the demo video must show it.** A feature that only appears in the writeup does not count.
- **The writeup must list the AI tools used** (Claude Code).

## Architecture decisions

| Layer | Choice |
|---|---|
| Frontend | React, hosted on AWS Amplify Hosting |
| API | Amazon API Gateway (HTTP API) |
| Compute | AWS Lambda, Python 3.12 |
| Database | Amazon DynamoDB, on-demand billing |
| Orchestration | AWS Step Functions, with a Map state that runs several solver attempts in parallel and keeps the best |
| Infrastructure as code | AWS SAM |
| Region | `ap-south-1` (Mumbai) |

Lambda runs Python 3.12, but the machine's default `python3` is newer. Do not use language or library features added after 3.12, and create the virtualenv with `python3.12`.

## Algorithm decision

- Build a greedy start, then improve it with simulated annealing using delta scoring: re-score only what a move changes.
- A late RSVP uses the same search, starting from the current plan, with a penalty for every already-seated guest who is moved.
- **Do not use** OR-Tools, CP-SAT, PuLP, genetic algorithms or random shuffle-and-retry.

## Commit rules

- Make small commits with conventional messages: `feat:`, `fix:`, `docs:`, `chore:`, `test:`.
- **Never rewrite or backdate history**: no amend, rebase, squash or force push. Fix a mistake with a new commit.
- **Never commit secrets**: no AWS keys, `.env` files, tokens or personal invitation links.

## Working rules

- **Ask before creating or deleting any AWS resource.** That includes `sam deploy`, `sam delete` and any console or CLI change.
- **When the user must do something manually** (console steps, `aws configure`, verification and so on), say so clearly and give the exact steps or commands.
