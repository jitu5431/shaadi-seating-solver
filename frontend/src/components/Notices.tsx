import { useState } from 'react';
import { isSessionId } from '../config';
import type { Access } from '../types';

const HINT_KEY = 'shaadi-solver:hint-dismissed';

function hintDismissed(): boolean {
  try {
    return window.localStorage.getItem(HINT_KEY) === '1';
  } catch {
    return false;
  }
}

/** A one-line hint for a first visit, until it is dismissed. */
export function FirstVisitHint() {
  const [hidden, setHidden] = useState(hintDismissed);
  if (hidden) return null;
  return (
    <div className="hint" role="note">
      <p>
        <strong>New here?</strong> 1. Press <strong>Generate seating plan</strong> to seat every guest. 2. Explore the floor
        plan: search for a guest, or press a hard rule to see it. 3. Add a late RSVP to see how few guests have to move.
      </p>
      <button
        type="button"
        className="quiet"
        onClick={() => {
          setHidden(true);
          try {
            window.localStorage.setItem(HINT_KEY, '1');
          } catch {
            // private browsing: the hint simply comes back next time
          }
        }}
      >
        Got it
      </button>
    </div>
  );
}

/** The API could not be reached, or answered with an error, while loading. */
export function LoadError({ message, apiUrl, onRetry }: { message: string; apiUrl: string; onRetry(): void }) {
  return (
    <div className="notice notice-error" role="alert">
      <h2>The event could not be loaded</h2>
      <p>{message}</p>
      <p className="muted">
        This page talks to the API at <code>{apiUrl}</code>. On this machine, start it with{' '}
        <code>backend/.venv/bin/python scripts/dev_server.py --seed demo</code>, or point <code>VITE_API_URL</code> at
        another API.
      </p>
      <button type="button" className="primary" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}

/** The event does not exist (yet). Locally: offer to load the sample wedding under its name.
 * On the public demo, where visitors cannot load it, offer a new demo copy instead. */
export function MissingEvent({
  eventId,
  access = 'open',
  onLoadSample,
  onNewCopy,
}: {
  eventId: string;
  access?: Access;
  onLoadSample(): void;
  onNewCopy(): void;
}) {
  if (access === 'sessions') {
    return (
      <div className="notice" role="status">
        <h2>{isSessionId(eventId) ? 'This demo copy is no longer here' : `There is no event called “${eventId}”`}</h2>
        <p>
          Each visitor gets an own copy of the sample winter wedding (400 guests in 110 parties, 46 tables), which is deleted
          7 days after it is made.
        </p>
        <button type="button" className="primary" onClick={onNewCopy}>
          Start a new demo copy
        </button>
      </div>
    );
  }
  return (
    <div className="notice" role="status">
      <h2>There is no event called “{eventId}” yet</h2>
      <p>Load the sample winter wedding (400 guests in 110 parties, 46 tables) under this name to try the solver.</p>
      <button type="button" className="primary" onClick={onLoadSample}>
        Load the sample guests
      </button>
    </div>
  );
}

/** Making the visitor's own copy of the sample failed. */
export function SessionError({ message, onRetry }: { message: string; onRetry(): void }) {
  return (
    <div className="notice notice-error" role="alert">
      <h2>Your copy of the sample could not be made</h2>
      <p>{message}</p>
      <button type="button" className="primary" onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}

/** A production build made without VITE_API_URL: there is no API to call, and the page
 * says so rather than quietly trying localhost. */
export function MissingApi() {
  return (
    <div className="notice notice-error" role="alert">
      <h2>This build has no API address</h2>
      <p>
        Set <code>VITE_API_URL</code> to the API’s address (the <code>ApiUrl</code> output of the backend stack) where
        the frontend is built, then build it again.
      </p>
    </div>
  );
}
