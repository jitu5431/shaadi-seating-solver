# Shaadi Seating Solver: web UI

React 19, TypeScript and Vite. Four tabs for the hosts, and one public page.

| File | What it is |
|---|---|
| `src/App.tsx` | The start page, the tabs, and every call that changes something |
| `src/components/VenueEditor.tsx` | Venue: draw, move and resize on each floor |
| `src/components/VenueCanvas.tsx` | One floor as SVG, used everywhere a plan is shown |
| `src/components/GuestList.tsx` | Guests: add, paste, edit |
| `src/components/Seating.tsx` | Seating: arrange, find someone, free a seat |
| `src/components/Requests.tsx` | Requests: the link to share and the priority order |
| `src/components/JoinPage.tsx` | The public page, `?join=CODE` |
| `src/venue.ts` | Sizes, chairs, starting venues, pasted lists |
| `src/api.ts` | The API (docs/api.md). Only GETs are retried |

## Run it

Node 22.12 or later, and the API. From the repository root:

```sh
backend/.venv/bin/python scripts/dev_server.py     # on Windows: backend/.venv/Scripts/python
cd frontend && npm ci && npm run dev               # http://localhost:5173
```

| Setting | Default | Meaning |
|---|---|---|
| `VITE_API_URL` | `http://localhost:8787` in `npm run dev` only | The API's address. A production build needs it |
| `VITE_SOLVE_ATTEMPTS`, `VITE_SOLVE_SECONDS` | 4, 3 | Parallel attempts per arrangement, and seconds for each |

## Test it

```sh
npm test            # unit tests
npm run build       # type-check and build
npx playwright install chromium && npm run test:e2e   # the whole app in a browser, with a local API
```
