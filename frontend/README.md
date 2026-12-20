# Shaadi Seating Solver: web UI

React, TypeScript and Vite. The page loads an event from the API and shows:

- the event in numbers: guests, tables, elders, wheelchair users;
- a **Generate seating plan** button, with the run's steps;
- the floor plan from the stage to the entrance: tables coloured by zone (warm, normal, draughty), a chip per guest with elder and wheelchair icons and a colour per party, and a badge per hard rule (e.g. "Uncles apart: OK");
- the plan's quality: hard violations, elders at warm tables, families kept together, the total penalty, and the parallel attempts compared (best, median, worst);
- a **Late RSVP** form. After the repair, the guests who moved are highlighted on the floor plan and listed with their old and new tables.

Written from scratch for this project (MIT, like the rest of the repository). The party colours are a standard 8-colour chart palette, checked for colour-blind readers.

## Run it

You need Node 22.12 or later, and the API. Both commands start from the repository root:

```sh
backend/.venv/bin/python scripts/dev_server.py --seed demo   # the API on http://localhost:8787
cd frontend && npm install && npm run dev                     # the UI on http://localhost:5173
```

| Setting | Default | Meaning |
|---|---|---|
| `VITE_API_URL` | `http://localhost:8787` | The API's base URL, e.g. the `ApiUrl` output of the AWS stack. Vite reads it when `npm run dev` or `npm run build` starts, so rebuild after changing it. |
| `VITE_EVENT_ID` | `demo` | The event to show. The page address can choose another: `?event=my-wedding`. |

An event that does not exist yet gets a **Load the sample guests** button, which loads the 400-guest sample under that name.

How the run's steps are shown: the API reports only whether a run is `RUNNING`, `SUCCEEDED` or `FAILED`. So the page shows "Preparing" until the API accepts the run, "Solving N attempts in parallel" while it runs, "Choosing the best" while it fetches the saved plan, then "Saved as plan version N".

## Test it

```sh
npm test               # Vitest and React Testing Library: components and page flows
npm run typecheck
npm run build          # type-check, then build into dist/

npx playwright install chromium   # once
npm run test:e2e       # Playwright: starts the API (port 8799) and the UI (port 5174), then drives Chromium
```

The component tests mock the API with the request and response examples in [`docs/api.md`](../docs/api.md), the same examples the backend's `test_api_docs.py` checks against the real handlers. The end-to-end tests run against the real local API, in memory and without AWS: they generate a plan with 0 hard violations, seat a late family and check the highlighted moves, and check the message for a party that cannot be seated.
