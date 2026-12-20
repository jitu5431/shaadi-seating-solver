// Where the API is, which event to show, and how the page runs the solver.
//
// Every VITE_ setting is read when the frontend is built (or when `npm run dev` starts).

// The local dev server: backend/.venv/bin/python scripts/dev_server.py --seed demo
export const DEFAULT_API_URL = 'http://localhost:8787';

/** The API's address: VITE_API_URL, else the local dev server, but only in development.
 * A production build without VITE_API_URL has none, and the page says so instead of
 * quietly calling localhost. */
export function apiUrlFrom(configured: string | undefined, dev: boolean): string | null {
  const url = (configured ?? '').trim().replace(/\/+$/, '');
  if (url) return url;
  return dev ? DEFAULT_API_URL : null;
}

export const API_URL: string | null = apiUrlFrom(import.meta.env.VITE_API_URL, import.meta.env.DEV);

// The event comes from the page address (?event=my-wedding), else VITE_EVENT_ID, else "demo".
export function eventIdFromLocation(search: string = window.location.search): string {
  return new URLSearchParams(search).get('event') || import.meta.env.VITE_EVENT_ID || 'demo';
}

/** A visitor's own copy of the sample on the public demo (POST /sessions): session- and 24 hex digits. */
export function isSessionId(eventId: string): boolean {
  return /^session-[0-9a-f]{24}$/.test(eventId);
}

/** How the page names an event: a demo copy's long random id means nothing to a visitor. */
export function eventLabel(eventId: string): string {
  return isSessionId(eventId) ? 'your demo copy' : eventId;
}

/** Put the event in the page address without reloading, so the visitor can come back to it. */
export function rememberEvent(eventId: string): void {
  const url = new URL(window.location.href);
  url.searchParams.set('event', eventId);
  window.history.replaceState(window.history.state, '', url);
}

/** A number setting within the API's range, or the default when it is unset or out of range. */
export function numberSetting(raw: string | undefined, fallback: number, min: number, max: number, whole = true): number {
  if (raw === undefined || raw.trim() === '') return fallback;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < min || value > max || (whole && !Number.isInteger(value))) return fallback;
  return value;
}

// The solver runs. The API accepts 1 to 8 attempts and 0 to 60 seconds per attempt.
// Generate seating plan: 4 attempts of 5 seconds (VITE_SOLVE_ATTEMPTS, VITE_SOLVE_SECONDS).
// Late RSVP: 2 attempts of 3 seconds (VITE_RSVP_ATTEMPTS, VITE_RSVP_SECONDS).
export const SOLVE_ATTEMPTS = numberSetting(import.meta.env.VITE_SOLVE_ATTEMPTS, 4, 1, 8);
export const SOLVE_SECONDS = numberSetting(import.meta.env.VITE_SOLVE_SECONDS, 5, 0, 60, false);
export const RSVP_ATTEMPTS = numberSetting(import.meta.env.VITE_RSVP_ATTEMPTS, 2, 1, 8);
export const RSVP_SECONDS = numberSetting(import.meta.env.VITE_RSVP_SECONDS, 3, 0, 60, false);

// How often to ask whether a run has finished: soon at first (a late RSVP takes well
// under a second), then once a second, as docs/api.md suggests.
export const POLL_SCHEDULE_MS = [250, 250, 500, 500];
export const POLL_MS = 1000;
// Stop waiting after this long, and offer to check again. The run may still finish.
export const MAX_WAIT_MS = 3 * 60 * 1000;
// Polls that may fail in a row before the page reports that it lost contact.
export const MAX_POLL_FAILURES = 3;
