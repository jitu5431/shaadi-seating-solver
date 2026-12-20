// Where the API is, and which event to show.
//
// VITE_API_URL is read when the frontend is built (or when `npm run dev` starts). The
// default is the local dev server: backend/.venv/bin/python scripts/dev_server.py --seed demo
export const DEFAULT_API_URL = 'http://localhost:8787';
export const API_URL: string = (import.meta.env.VITE_API_URL || DEFAULT_API_URL).replace(/\/+$/, '');

// The event comes from the page address (?event=my-wedding), else VITE_EVENT_ID, else "demo".
export function eventIdFromLocation(search: string = window.location.search): string {
  return new URLSearchParams(search).get('event') || import.meta.env.VITE_EVENT_ID || 'demo';
}

// How many solver attempts a "Generate seating plan" runs in parallel (the API allows 1 to 8),
// and each attempt's time budget in seconds (the API's default). A late RSVP uses the API's
// defaults: 2 attempts of 3 seconds.
export const SOLVE_ATTEMPTS = 8;
export const SOLVE_SECONDS = 5;
// How often to ask whether a run has finished. docs/api.md: once a second is plenty.
export const POLL_MS = 1000;
