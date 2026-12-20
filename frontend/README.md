# Shaadi Seating Solver: web UI

React 19, TypeScript and Vite. One page for the wedding organiser, top to bottom:

1. **The event in numbers**, from the API: guests, tables, elderly guests, wheelchair users and seat-equivalents. Then **Generate seating plan** and **Print seating chart**.
2. **The run**, step by step: Preparing request, Optimizing seating (N attempts), Loading saved seating plan, Saved as plan version N. Each step shows its time.
3. **Hard rules** as badges. Press one to see the guests and tables it concerns, e.g. the two uncles at their actual tables. **Seating quality** tiles show guests seated, hard violations, elder warmth, wheelchair accessibility, families kept together, the total soft penalty and the execution time.
4. **The floor plan**, from the stage to the main entrance:
   - tables coloured by zone (warm, normal, draughty), with accessible tables and their occupancy in seat-equivalents;
   - for the sample hall, a to-scale overview with the step-free route;
   - a chip per guest, in the party's colour, with elder and wheelchair icons;
   - search by name, guest id, party id or table id, and filters: all guests, elders, wheelchair users, moved guests, newly added guests;
   - select a guest to highlight their family, or a table to see why it is set up that way.
5. **Late RSVP**: a form for the late family (up to 20 guests: ages and wheelchair use). After the repair, the result is compared with the previous plan:
   - the share of existing guests who kept their table, shown large;
   - new, unchanged, relocated and protected guests moved, and hard violations;
   - the moved guests with their old and new tables;
   - Before RSVP and After RSVP views of the floor plan, and "affected tables only".
6. **Solver details**, folded away: the penalty breakdown, the attempts compared (best, median, worst) and the environment.

Every number and sentence on the page is computed from the API's event, plans and diff (`src/comparison.ts`, `src/explain.ts`). Nothing is hard-coded. The sample benchmark (total soft penalty 104) appears only for the original 400-guest sample with the default scoring.

Written from scratch for this project (MIT, like the rest of the repository). The icons are drawn in `src/components/Icon.tsx`. The party colours are a standard 8-colour chart palette, checked for colour-blind readers.

## Run it

You need Node 22.12 or later (`.nvmrc`) and the API. Both commands start from the repository root:

```sh
backend/.venv/bin/python scripts/dev_server.py --seed demo   # the API on http://localhost:8787
cd frontend && npm ci && npm run dev                          # the UI on http://localhost:5173
```

| Setting | Default | Meaning |
|---|---|---|
| `VITE_API_URL` | `http://localhost:8787` in `npm run dev` only | The API's base URL, e.g. the `ApiUrl` output of the AWS stack. A production build without it shows "This build has no API address" and never calls localhost. |
| `VITE_EVENT_ID` | `demo` | The event to show. The page address can choose another: `?event=my-wedding`. |
| `VITE_SOLVE_ATTEMPTS`, `VITE_SOLVE_SECONDS` | 4, 5 | Generate seating plan: parallel attempts and seconds per attempt. |
| `VITE_RSVP_ATTEMPTS`, `VITE_RSVP_SECONDS` | 2, 3 | Late RSVP: the same for a repair. |

The API accepts 1 to 8 attempts of 0 to 60 seconds; a value outside that range falls back to the default. Vite reads these settings when `npm run dev` or `npm run build` starts, so restart or rebuild after changing one.

An event that does not exist yet gets a **Load the sample guests** button, which loads the 400-guest sample under that name. On the public demo (the API's `/health` says `"access": "sessions"`), the page instead starts the visitor's own copy of the sample with `POST /sessions` and puts its id in the address; it offers no seeding or reset, only **Start a new demo copy**.

### How a run is shown

The API reports only whether a run is `RUNNING`, `SUCCEEDED` or `FAILED`. The page therefore names the step it is waiting for, and shows no percentages:

- **Times** are measured in the browser, from sending the request until the run was seen to finish. The page says whether they came from the local API or from AWS. The local figures are not AWS measurements.
- **"In parallel"** appears only when the attempts' solver times add up to more than the whole run took.
- **A saved plan** is shown as saved only when its version and execution id match the run's. Otherwise the page says it cannot confirm which request saved it.
- **Lost contact.** If the answer is lost, the outcome is "unknown", not "failed". **Check again** reads the same execution again and never sends the request twice. Another late RSVP is blocked until then, so a family is not added twice.
- **Stopped waiting.** After 3 minutes the page stops waiting and says the run may still finish.
- **Nothing saved.** A late party that cannot be seated gets the API's reason, and the previous plan stays as it was.

### Print

**Print seating chart** prints one card per table: the table number, the guests' names, party ids, the count and the plan version. Cards are never cut across pages. It leaves out ages, wheelchair use, rules and the optimiser's details.

## Test it

```sh
npm test               # Vitest and React Testing Library: components, page flows and the run's states
npm run typecheck
npm run build          # type-check, then build into dist/

npx playwright install chromium   # once
npm run test:e2e       # Playwright: starts the API (port 8799) and the UI (port 5174), then drives Chromium
SCREENSHOTS=1 npx playwright test -c playwright.demo.config.ts screenshots   # with sam local up: docs/screenshots/frontend/
```

The component tests mock the API with the request and response examples in [`docs/api.md`](../docs/api.md), the same examples the backend's `test_api_docs.py` checks against the real handlers.

The end-to-end tests run against the real local API, in memory and without AWS. They check the page against what the API itself returns:

- **S1.** A plan: 400 seated, 0 hard violations, no elder in the draught, every wheelchair user at an accessible table, the uncles apart, and the score next to the benchmark.
- **S2.** The Sharma family's late RSVP: the counts and the share recomputed from the diff, every moved guest highlighted at their new table, Before RSVP and After RSVP, and affected tables only.
- **S3.** A party that cannot be seated: the reason is shown, and the previous plan is unchanged.
- **S4.** Search a guest, highlight a family, find both uncles, open an accessible table, and print.

## Hosting on AWS Amplify

`amplify.yml` at the repository root builds this folder: Node 22 (`.nvmrc`; `.npmrc` refuses older versions), `npm ci`, `npm run build`, output `dist`. Before installing, `scripts/check-api-url.mjs` stops a hosted build that has no `https://` `VITE_API_URL`. The console steps are in [`docs/AWS_HANDOFF.md`](../docs/AWS_HANDOFF.md), section 5. Nothing has been deployed yet.
