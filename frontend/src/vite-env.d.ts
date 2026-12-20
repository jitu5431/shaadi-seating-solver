/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** The API's base URL, e.g. https://abc123.execute-api.ap-south-1.amazonaws.com. Default http://localhost:8787. */
  readonly VITE_API_URL?: string;
  /** The event to show when the address has no ?event=. Default "demo". */
  readonly VITE_EVENT_ID?: string;
  /** Solver attempts per "Generate seating plan" (1 to 8). Default 4. */
  readonly VITE_SOLVE_ATTEMPTS?: string;
  /** Seconds per solve attempt (0 to 60). Default 5. */
  readonly VITE_SOLVE_SECONDS?: string;
  /** Repair attempts per late RSVP (1 to 8). Default 2. */
  readonly VITE_RSVP_ATTEMPTS?: string;
  /** Seconds per repair attempt (0 to 60). Default 3. */
  readonly VITE_RSVP_SECONDS?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
