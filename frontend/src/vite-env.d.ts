/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** The API's base URL, e.g. https://abc123.execute-api.ap-south-1.amazonaws.com. Default http://localhost:8787. */
  readonly VITE_API_URL?: string;
  /** The event to show when the address has no ?event=. Default "demo". */
  readonly VITE_EVENT_ID?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
