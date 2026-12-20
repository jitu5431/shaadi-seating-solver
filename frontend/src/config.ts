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

const LAST = 'wedding';

/** The wedding this browser opened last, for a visit without its address. */
export const lastWedding = (): string | null => window.localStorage.getItem(LAST);

/** Put a wedding or a seat request in the page address without reloading, so a reload comes back to it. */
export function setAddress(params: Record<string, string>): void {
  if (params.event) window.localStorage.setItem(LAST, params.event);
  window.history.replaceState(null, '', `${window.location.pathname}?${new URLSearchParams(params)}`);
}

/** A number setting within the API's range, or the default when it is unset or out of range. */
export function numberSetting(raw: string | undefined, fallback: number, min: number, max: number, whole = true): number {
  if (raw === undefined || raw.trim() === '') return fallback;
  const value = Number(raw);
  if (!Number.isFinite(value) || value < min || value > max || (whole && !Number.isInteger(value))) return fallback;
  return value;
}

// The solver: 4 attempts of 3 seconds unless set (the API takes 1 to 8 attempts of 0 to 60 seconds).
export const SOLVE_ATTEMPTS = numberSetting(import.meta.env.VITE_SOLVE_ATTEMPTS, 4, 1, 8);
export const SOLVE_SECONDS = numberSetting(import.meta.env.VITE_SOLVE_SECONDS, 3, 0, 60, false);

export const POLL_MS = 1000;
/** Stop waiting for a solve after this long. */
export const MAX_WAIT_MS = 3 * 60 * 1000;
/** How often the request list and a guest's own request refresh. */
export const REFRESH_MS = 15_000;
