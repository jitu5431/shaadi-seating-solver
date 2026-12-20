import { useMemo } from 'react';
import { createApi, type Api } from './api';
import { ChangesPanel } from './components/ChangesPanel';
import { EventHeader } from './components/EventHeader';
import { FloorPlan } from './components/FloorPlan';
import { MetricsPanel } from './components/MetricsPanel';
import { FirstVisitHint, LoadError, MissingEvent, RunFailure } from './components/Notices';
import { RsvpForm } from './components/RsvpForm';
import { RunProgress } from './components/RunProgress';
import { API_URL, eventIdFromLocation, POLL_MS } from './config';
import { lateChange, wheelchairSeats } from './plan';
import { useSeating } from './useSeating';

export interface AppProps {
  api?: Api;
  eventId?: string;
  pollMs?: number;
}

const defaultApi = createApi(API_URL);

export default function App({ api = defaultApi, eventId = eventIdFromLocation(), pollMs = POLL_MS }: AppProps) {
  const s = useSeating(api, eventId, pollMs);
  const change = useMemo(() => (s.event && s.plan ? lateChange(s.event, s.plan) : null), [s.event, s.plan]);
  const failed = s.run !== null && (s.run.phase === 'failed' || s.run.phase === 'error');
  const ready = s.status === 'ready' && s.event !== null;

  return (
    <>
      <a className="skip-link" href="#floor-title">
        Skip to the floor plan
      </a>
      <EventHeader eventId={eventId} event={s.event} />
      <main className="app-main">
        <FirstVisitHint />

        {s.status === 'loading' && (
          <p className="loading" role="status">
            <span className="spinner" aria-hidden="true" /> Loading the event…
          </p>
        )}
        {s.status === 'error' && <LoadError message={s.loadError ?? ''} apiUrl={api.baseUrl} onRetry={s.reload} />}
        {s.status === 'missing' && <MissingEvent eventId={eventId} onLoadSample={() => void s.loadSample()} />}

        {ready && (
          <div className="toolbar">
            <button type="button" className="primary large" onClick={() => void s.generate()} disabled={s.busy}>
              Generate seating plan
            </button>
            <p className="toolbar-note">
              {s.plan
                ? `Showing plan version ${s.plan.version}. Generating again makes a new version.`
                : 'Seats every guest: elders warm, wheelchairs at accessible tables, families together.'}
            </p>
          </div>
        )}

        <div className="run-area" aria-live="polite">
          {s.run && !failed && <RunProgress run={s.run} />}
        </div>
        {s.run && failed && <RunFailure run={s.run} hasPlan={s.plan !== null} onDismiss={s.dismissRun} />}

        {ready && s.event && (
          <>
            <div className="panels">
              <MetricsPanel plan={s.plan} attempts={s.attempts} />
              <RsvpForm
                blockedReason={s.plan ? null : 'Generate a seating plan first, then add late guests to it.'}
                busy={s.busy}
                perWheelchair={wheelchairSeats(s.event)}
                onSubmit={s.addLateRsvp}
              />
              <ChangesPanel change={change} />
            </div>
            <FloorPlan event={s.event} plan={s.plan} />
          </>
        )}
      </main>
      <footer className="app-footer">
        <p>
          Shaadi Seating Solver · API <code>{api.baseUrl}</code>
        </p>
      </footer>
    </>
  );
}
