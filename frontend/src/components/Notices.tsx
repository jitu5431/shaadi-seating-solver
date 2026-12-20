import { useState } from 'react';
import type { Run } from '../useSeating';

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
        <strong>New here?</strong> Press <strong>Generate seating plan</strong> to seat every guest, then add a late
        RSVP to see who has to move.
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

/** The event does not exist yet: offer to load the sample wedding under its name. */
export function MissingEvent({ eventId, onLoadSample }: { eventId: string; onLoadSample(): void }) {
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

/** A run that ended without a plan (FAILED), or a request the API refused. */
export function RunFailure({ run, hasPlan, onDismiss }: { run: Run; hasPlan: boolean; onDismiss(): void }) {
  const title =
    run.kind === 'solve'
      ? run.failedRun
        ? 'No valid seating plan exists for this event'
        : 'The seating plan could not be generated'
      : run.failedRun
        ? `${run.partyName ?? 'The late party'} cannot be seated`
        : `The late RSVP for ${run.partyName ?? 'the party'} was not sent`;
  const unchanged = hasPlan ? 'Nothing was saved: the previous plan is unchanged.' : 'Nothing was saved.';
  const fix =
    run.kind === 'solve'
      ? 'Change the event as the message says, then generate the plan again.'
      : 'Check the party, or free up the space the message names, then send the RSVP again.';
  return (
    <div className="notice notice-error" role="alert" data-testid="run-failure">
      <h2>
        <span aria-hidden="true">✗ </span>
        {title}
      </h2>
      <p className="failure-reason">{run.message}</p>
      <p>{unchanged}</p>
      {run.failedRun && <p className="muted">{fix}</p>}
      <button type="button" className="secondary" onClick={onDismiss}>
        Dismiss
      </button>
    </div>
  );
}
