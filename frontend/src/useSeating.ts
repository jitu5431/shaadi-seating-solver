// The page's data: the event, its latest plan and the run in progress. Loads them,
// starts a solve or a late RSVP, and polls the execution until it finishes.
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, errorMessage, isNotFound, type Api } from './api';
import { SOLVE_ATTEMPTS, SOLVE_SECONDS } from './config';
import type { AttemptSummary, EventData, Execution, Plan, RsvpRequest } from './types';

export type LoadStatus = 'loading' | 'ready' | 'missing' | 'error';

/** The steps of a run, as the page can see them: the API reports only RUNNING, SUCCEEDED
 * or FAILED, so "preparing" lasts until the run is accepted, "solving" while it is
 * RUNNING, and "choosing" while the saved plan is fetched. */
export type RunPhase = 'preparing' | 'solving' | 'choosing' | 'saved' | 'failed' | 'error';

export interface Run {
  kind: 'solve' | 'rsvp';
  phase: RunPhase;
  attempts: number;
  partyName?: string;
  version?: number;
  score?: number;
  /** Why it failed: a FAILED execution's error, or the API's answer. */
  message?: string;
  /** A FAILED execution (the request was accepted, and nothing was saved). */
  failedRun?: boolean;
}

export interface Seating {
  status: LoadStatus;
  loadError: string | null;
  event: EventData | null;
  plan: Plan | null;
  attempts: AttemptSummary[] | null;
  run: Run | null;
  busy: boolean;
  reload(): void;
  loadSample(): Promise<void>;
  generate(): Promise<void>;
  addLateRsvp(request: RsvpRequest): Promise<boolean>;
  dismissRun(): void;
}

/** Give up waiting for a run after this long (a solve takes seconds). */
const MAX_WAIT_MS = 5 * 60 * 1000;
/** Polls that may fail in a row (e.g. a dropped connection) before giving up. */
const MAX_POLL_FAILURES = 3;

class Stopped extends Error {}

export function useSeating(api: Api, eventId: string, pollMs: number): Seating {
  const [status, setStatus] = useState<LoadStatus>('loading');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [event, setEvent] = useState<EventData | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [attempts, setAttempts] = useState<AttemptSummary[] | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  const running = useRef(false);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const attemptsOf = useCallback(
    async (p: Plan): Promise<AttemptSummary[] | null> => {
      try {
        return (await api.getExecution(p.executionId)).result?.attempts ?? null;
      } catch {
        return null; // the comparison is extra: the plan stands without it
      }
    },
    [api],
  );

  const load = useCallback(async () => {
    setStatus('loading');
    setLoadError(null);
    try {
      const loaded = await api.getEvent(eventId);
      let latest: Plan | null = null;
      try {
        latest = await api.getLatestPlan(eventId);
      } catch (error) {
        if (!isNotFound(error)) throw error;
      }
      const latestAttempts = latest ? await attemptsOf(latest) : null;
      if (!alive.current) return;
      setEvent(loaded);
      setPlan(latest);
      setAttempts(latestAttempts);
      setStatus('ready');
    } catch (error) {
      if (!alive.current) return;
      setStatus(isNotFound(error) ? 'missing' : 'error');
      setLoadError(errorMessage(error));
    }
  }, [api, eventId, attemptsOf]);

  useEffect(() => {
    void load();
  }, [load]);

  const wait = useCallback(
    (ms: number) =>
      new Promise<void>((resolve, reject) => {
        setTimeout(() => (alive.current ? resolve() : reject(new Stopped())), ms);
      }),
    [],
  );

  /** Poll an execution until it is no longer RUNNING. */
  const follow = useCallback(
    async (execution: Execution): Promise<Execution> => {
      const started = Date.now();
      let current = execution;
      let failures = 0;
      while (current.status === 'RUNNING') {
        if (Date.now() - started > MAX_WAIT_MS) {
          throw new ApiError(0, 'timeout', 'The run is taking much longer than expected. Reload the page to check on it.');
        }
        await wait(pollMs);
        try {
          current = await api.getExecution(current.executionId);
          failures = 0;
        } catch (error) {
          failures += 1;
          if (!(error instanceof ApiError && error.status === 0) || failures >= MAX_POLL_FAILURES) throw error;
        }
      }
      return current;
    },
    [api, pollMs, wait],
  );

  const begin = useCallback((first: Run) => {
    if (running.current) return false;
    running.current = true;
    setBusy(true);
    setRun(first);
    return true;
  }, []);

  const finish = useCallback(() => {
    running.current = false;
    if (alive.current) setBusy(false);
  }, []);

  const generate = useCallback(async () => {
    if (!begin({ kind: 'solve', phase: 'preparing', attempts: SOLVE_ATTEMPTS })) return;
    let parallel = SOLVE_ATTEMPTS;
    try {
      const started = await api.startSolve(eventId, { attempts: SOLVE_ATTEMPTS, seconds: SOLVE_SECONDS });
      parallel = Number(started.input.attempts) || SOLVE_ATTEMPTS;
      setRun({ kind: 'solve', phase: 'solving', attempts: parallel });
      const done = await follow(started);
      if (done.status === 'FAILED' || !done.result) {
        setRun({
          kind: 'solve',
          phase: 'failed',
          attempts: parallel,
          failedRun: true,
          message: done.error ?? 'The run ended without a plan.',
        });
        return;
      }
      setRun({ kind: 'solve', phase: 'choosing', attempts: parallel });
      const latest = await api.getLatestPlan(eventId);
      if (!alive.current) return;
      setPlan(latest);
      setAttempts(done.result.attempts);
      setRun({ kind: 'solve', phase: 'saved', attempts: parallel, version: latest.version, score: latest.score });
    } catch (error) {
      if (error instanceof Stopped || !alive.current) return;
      setRun({ kind: 'solve', phase: 'error', attempts: parallel, message: errorMessage(error) });
    } finally {
      finish();
    }
  }, [api, eventId, begin, finish, follow]);

  const addLateRsvp = useCallback(
    async (request: RsvpRequest): Promise<boolean> => {
      const partyName = request.party;
      if (!begin({ kind: 'rsvp', phase: 'preparing', attempts: 0, partyName })) return false;
      let parallel = 0;
      try {
        const started = await api.startRsvp(eventId, request);
        parallel = Number(started.input.attempts) || 0;
        setRun({ kind: 'rsvp', phase: 'solving', attempts: parallel, partyName });
        const done = await follow(started);
        if (done.status === 'FAILED' || !done.result) {
          setRun({
            kind: 'rsvp',
            phase: 'failed',
            attempts: parallel,
            partyName,
            failedRun: true,
            message: done.error ?? 'The run ended without a plan.',
          });
          return false;
        }
        setRun({ kind: 'rsvp', phase: 'choosing', attempts: parallel, partyName });
        const [updated, latest] = await Promise.all([api.getEvent(eventId), api.getLatestPlan(eventId)]);
        if (!alive.current) return false;
        setEvent(updated);
        setPlan(latest);
        setAttempts(done.result.attempts);
        setRun({ kind: 'rsvp', phase: 'saved', attempts: parallel, partyName, version: latest.version, score: latest.score });
        return true;
      } catch (error) {
        if (error instanceof Stopped || !alive.current) return false;
        setRun({ kind: 'rsvp', phase: 'error', attempts: parallel, partyName, message: errorMessage(error) });
        return false;
      } finally {
        finish();
      }
    },
    [api, eventId, begin, finish, follow],
  );

  const loadSample = useCallback(async () => {
    setStatus('loading');
    try {
      await api.seed(eventId);
    } catch (error) {
      if (!alive.current) return;
      setStatus('error');
      setLoadError(errorMessage(error));
      return;
    }
    await load();
  }, [api, eventId, load]);

  const reload = useCallback(() => void load(), [load]);
  const dismissRun = useCallback(() => setRun(null), []);

  return { status, loadError, event, plan, attempts, run, busy, reload, loadSample, generate, addLateRsvp, dismissRun };
}
