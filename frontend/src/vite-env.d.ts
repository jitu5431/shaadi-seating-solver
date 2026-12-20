/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** The API's base URL, e.g. https://abc123.execute-api.ap-south-1.amazonaws.com. Default http://localhost:8787. */
  readonly VITE_API_URL?: string;
  /** Solver attempts per arrangement (1 to 8). Default 4. */
  readonly VITE_SOLVE_ATTEMPTS?: string;
  /** Seconds per solve attempt (0 to 60). Default 3. */
  readonly VITE_SOLVE_SECONDS?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
