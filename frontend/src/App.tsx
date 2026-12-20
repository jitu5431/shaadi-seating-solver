import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createApi, errorMessage, type Api } from './api';
import { isOriginalSample, SAMPLE_BENCHMARK, scoredWithDefaults } from './benchmark';
import { buildComparison } from './comparison';
import { ComparisonPanel } from './components/ComparisonPanel';
import { EventHeader, EventSummary } from './components/EventHeader';
import { FloorPlan, type PlanView, type Selection } from './components/FloorPlan';
import { MetricsPanel, SolverDetails } from './components/MetricsPanel';
import { FirstVisitHint, LoadError, MissingApi, MissingEvent, SessionError } from './components/Notices';
import { PrintChart } from './components/PrintChart';
import { RsvpForm } from './components/RsvpForm';
import { RuleBadges } from './components/RuleBadges';
import { environmentLabel, RunStatus } from './components/RunStatus';
import { API_URL, eventIdFromLocation, eventLabel, isSessionId, rememberEvent } from './config';
import { rsvpReasons } from './explain';
import { ruleChecks, wheelchairSeats } from './plan';
import type { Access } from './types';
import { useSeating } from './useSeating';
import { venueFor } from './venues';

export interface AppProps {
  /** The API; by default the one at API_URL. Null when there is none (a build without VITE_API_URL). */
  api?: Api | null;
  /** The event to show (tests). By default the page address chooses, or on the public demo
   * the visitor's own copy. */
  eventId?: string;
  /** Poll every this many ms (tests); by default soon at first, then once a second. */
  pollMs?: number;
  /** Stop waiting for a run after this long (tests). */
  maxWaitMs?: number;
}

const defaultApi = API_URL === null ? null : createApi(API_URL);
const LATE_GUEST = /^(.*) #\d+$/;

const prefersReducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

function scrollToId(id: string) {
  document.getElementById(id)?.scrollIntoView({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
}

export default function App({ api = defaultApi, eventId, pollMs, maxWaitMs }: AppProps) {
  if (!api) {
    return (
      <>
        <EventHeader />
        <main className="app-main">
          <MissingApi />
        </main>
      </>
    );
  }
  return <EventChooser api={api} eventId={eventId} pollMs={pollMs} maxWaitMs={maxWaitMs} />;
}

type Choice = { kind: 'choosing' } | { kind: 'chosen'; eventId: string; access: Access } | { kind: 'failed'; message: string };

/**
 * Which event the page shows: the one given (tests), else the page address's. On the public
 * demo (GET /health says access "sessions") every visitor works on an own copy of the sample:
 * the one in the address if it is a copy, else a new one from POST /sessions, whose id then
 * goes into the address so the visitor can come back to it.
 */
function EventChooser({ api, eventId, pollMs, maxWaitMs }: { api: Api; eventId?: string; pollMs?: number; maxWaitMs?: number }) {
  const [choice, setChoice] = useState<Choice>(eventId ? { kind: 'chosen', eventId, access: 'open' } : { kind: 'choosing' });
  const asked = useRef(false);

  const newCopy = useCallback(async () => {
    setChoice({ kind: 'choosing' });
    try {
      const created = await api.createSession();
      rememberEvent(created.eventId);
      setChoice({ kind: 'chosen', eventId: created.eventId, access: 'sessions' });
    } catch (error) {
      setChoice({ kind: 'failed', message: errorMessage(error) });
    }
  }, [api]);

  useEffect(() => {
    if (eventId || asked.current) return; // once per page, even when React runs effects twice
    asked.current = true;
    void (async () => {
      let access: Access = 'open';
      try {
        access = (await api.health()).access ?? 'open';
      } catch {
        // no answer: the dashboard reports that the API cannot be reached
      }
      const requested = eventIdFromLocation();
      if (access === 'sessions' && !isSessionId(requested)) await newCopy();
      else setChoice({ kind: 'chosen', eventId: requested, access });
    })();
  }, [api, eventId, newCopy]);

  if (choice.kind === 'chosen') {
    return (
      <Dashboard
        key={choice.eventId}
        api={api}
        eventId={choice.eventId}
        access={choice.access}
        onNewCopy={() => void newCopy()}
        pollMs={pollMs}
        maxWaitMs={maxWaitMs}
      />
    );
  }
  return (
    <>
      <EventHeader />
      <main className="app-main">
        {choice.kind === 'failed' ? (
          <SessionError message={choice.message} onRetry={() => void newCopy()} />
        ) : (
          <p className="loading" role="status">
            <span className="spinner" aria-hidden="true" /> Loading the event…
          </p>
        )}
      </main>
    </>
  );
}

interface DashboardProps {
  api: Api;
  eventId: string;
  access: Access;
  onNewCopy(): void;
  pollMs?: number;
  maxWaitMs?: number;
}

function Dashboard({ api, eventId, access, onNewCopy, pollMs, maxWaitMs }: DashboardProps) {
  const s = useSeating(api, eventId, { pollMs, maxWaitMs });
  const label = eventLabel(eventId);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [view, setView] = useState<PlanView>('after');
  const [affectedOnly, setAffectedOnly] = useState(false);
  const [shownVersion, setShownVersion] = useState<number | null>(null);

  // A new plan starts with a clean floor plan: no selection, after the RSVP, every table.
  const version = s.plan?.version ?? null;
  if (version !== shownVersion) {
    setShownVersion(version);
    setSelection(null);
    setView('after');
    setAffectedOnly(false);
  }

  const event = s.event;
  const plan = s.plan;
  const venue = useMemo(() => (event ? venueFor(event.tables) : null), [event]);
  const sample = useMemo(() => (event ? isOriginalSample(event) : false), [event]);
  const comparison = useMemo(
    () => (event && plan && plan.kind === 'rsvp' && s.previous ? buildComparison(event, plan, s.previous) : null),
    [event, plan, s.previous],
  );
  const checks = useMemo(() => (event && plan ? ruleChecks(event, plan.assignments) : null), [event, plan]);
  const perWheelchair = event ? wheelchairSeats(event) : 2;
  const reasons = useMemo(() => (event && comparison ? rsvpReasons(event, comparison, perWheelchair) : []), [event, comparison, perWheelchair]);
  const benchmark =
    sample && event && plan && plan.kind === 'solve' && scoredWithDefaults(event, plan) ? SAMPLE_BENCHMARK.totalPenalty : null;
  const seatedParties = useMemo(() => {
    const names = new Set<string>();
    for (const guest of event?.guests ?? []) {
      const late = LATE_GUEST.exec(guest.name);
      if (late) names.add(late[1]);
    }
    return [...names];
  }, [event]);

  // After a late RSVP is saved, bring its result into view.
  const savedRsvp = s.run?.kind === 'rsvp' && s.run.phase === 'saved' ? s.run.id : null;
  useEffect(() => {
    if (savedRsvp !== null) scrollToId('comparison-title');
  }, [savedRsvp]);

  const select = useCallback((next: Selection | null) => setSelection(next), []);
  const showAffected = useCallback(() => {
    setView('after');
    setAffectedOnly(true);
    scrollToId('floor-title');
  }, []);
  const ready = s.status === 'ready' && event !== null;
  const where = environmentLabel(s.health);
  const runStatus = (run: NonNullable<typeof s.run>) => (
    <RunStatus run={run} health={s.health} hasPlan={plan !== null} busy={s.busy} onCheckAgain={() => void s.checkAgain()} onDismiss={s.dismissRun} />
  );
  const solveRun = s.run?.kind === 'solve' ? s.run : null;
  const rsvpRun = s.run?.kind === 'rsvp' ? s.run : null;

  // A: the event and the main action; B: how good the plan is; C: the floor plan;
  // D: late RSVPs and what they changed; E: the solver's details, folded.
  return (
    <>
      <a className="skip-link" href="#floor-title">
        Skip to the floor plan
      </a>
      <EventHeader />
      <main className="app-main">
        <FirstVisitHint />

        {s.status === 'loading' && (
          <p className="loading" role="status">
            <span className="spinner" aria-hidden="true" /> Loading the event…
          </p>
        )}
        {s.status === 'error' && <LoadError message={s.loadError ?? ''} apiUrl={api.baseUrl} onRetry={s.reload} />}
        {s.status === 'missing' && (
          <MissingEvent eventId={eventId} access={access} onLoadSample={() => void s.loadSample()} onNewCopy={onNewCopy} />
        )}

        {ready && event && (
          <EventSummary eventId={label} event={event} plan={plan} busy={s.busy} onGenerate={() => void s.generate()} onPrint={() => window.print()} />
        )}
        {solveRun && runStatus(solveRun)}

        {ready && event && (
          <>
            <div className="quality">
              {checks && (
                <section className="panel rules" aria-labelledby="rules-title">
                  <h2 id="rules-title">
                    Hard rules <span className="heading-note">press one to see it on the floor plan</span>
                  </h2>
                  <RuleBadges
                    checks={checks}
                    selected={selection?.kind === 'rule' ? selection.id : null}
                    onSelect={(id) => select(id === null ? null : { kind: 'rule', id, scroll: 'center' })}
                  />
                </section>
              )}
              <MetricsPanel plan={plan} timing={s.planTiming} comparison={comparison} benchmark={benchmark} />
            </div>

            <FloorPlan
              event={event}
              plan={plan}
              comparison={comparison}
              venue={venue}
              selection={selection}
              onSelect={select}
              view={view}
              onView={setView}
              affectedOnly={affectedOnly}
              onAffectedOnly={setAffectedOnly}
            />

            <div className="rsvp-area">
              <RsvpForm
                blockedReason={plan ? null : 'Generate a seating plan first, then add late guests to it.'}
                lockedReason={
                  s.rsvpLocked ? 'The last late RSVP’s outcome is unknown. Check its status first, so the family is not added twice.' : null
                }
                busy={s.busy}
                perWheelchair={perWheelchair}
                seatedParties={seatedParties}
                onSubmit={s.addLateRsvp}
              />
              <div className="rsvp-result">
                {rsvpRun && runStatus(rsvpRun)}
                {comparison ? (
                  <ComparisonPanel comparison={comparison} reasons={reasons} onShowAffected={showAffected} />
                ) : (
                  !rsvpRun && (
                    <section className="panel rsvp-empty" aria-labelledby="rsvp-empty-title">
                      <h2 id="rsvp-empty-title">Late RSVP result</h2>
                      <p className="muted">
                        When a family answers late, its result appears here: how much of the existing seating stayed, who moved
                        where, and where the new guests sit.
                      </p>
                    </section>
                  )
                )}
              </div>
            </div>

            {plan && (
              <SolverDetails plan={plan} execution={s.planExecution} timing={s.planTiming} benchmark={benchmark} health={s.health} />
            )}
            {plan && <PrintChart eventId={label} event={event} plan={plan} />}
          </>
        )}
      </main>
      <footer className="app-footer">
        <p>Shaadi Seating Solver{where ? ` · connected to ${where}` : ''}</p>
      </footer>
    </>
  );
}
