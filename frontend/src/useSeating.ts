// The page's data: the event, its latest plan and the run in progress. Loads them, starts a
// solve or a late RSVP, follows the run until it ends, and checks that the plan it then
// shows is the one the run saved.
import { useCallback, useEffect, useRef, useState } from 'react';
import { errorMessage, isNotFound, outcomeUnknown, type Api } from './api';
import { previousSeating, type Seating } from './comparison';
import {
  MAX_POLL_FAILURES,
  MAX_WAIT_MS,
  POLL_MS,
  POLL_SCHEDULE_MS,
  RSVP_ATTEMPTS,
  RSVP_SECONDS,
  SOLVE_ATTEMPTS,
  SOLVE_SECONDS,
} from './config';
import { browserTiming, serverTiming, type RunTiming } from './plan';
import type { EventData, Execution, Health, Plan, RsvpRequest } from './types';

export type LoadStatus = 'loading' | 'ready' | 'missing' | 'error';

/**
 * Where a run is. The API reports only RUNNING, SUCCEEDED or FAILED, so the page shows what
 * it can see for itself:
 * - preparing: the request is on its way, until the API accepts it;
 * - optimizing: the API accepted it and the execution is RUNNING;
 * - loading: it SUCCEEDED, and the page is fetching the plan it saved;
 * - saved: the page shows that plan, checked to be the one this run saved.
 * And how a run can end otherwise:
 * - failed: the execution FAILED, and the latest plan is not one it saved (or the page could
 *   not check: then saveUnknown is set);
 * - refused: the API refused the request (4xx), so nothing started;
 * - unknown: the page lost contact, or stopped waiting, so it cannot tell what happened;
 * - unverified: the latest plan is not confirmed as the one this run saved.
 */
export type RunPhase = 'preparing' | 'optimizing' | 'loading' | 'saved' | 'failed' | 'refused' | 'unknown' | 'unverified';

/** Where contact was lost: sending the request, waiting for the run, or loading its plan. */
export type LostAt = 'start' | 'follow' | 'load';

/** performance.now() marks: request sent, accepted, run seen finished, its plan shown, and
 * when the page stopped following the run (however it ended). */
export interface RunTimes {
  started: number;
  accepted?: number;
  finished?: number;
  loaded?: number;
  ended?: number;
}

const ENDED: RunPhase[] = ['saved', 'failed', 'refused', 'unknown', 'unverified'];

export interface Run {
  id: number;
  kind: 'solve' | 'rsvp';
  phase: RunPhase;
  /** Attempts asked for, then as the API accepted them. */
  attempts: number;
  partyName?: string;
  /** The plan version shown when the run started. */
  baseVersion: number | null;
  executionId?: string;
  /** The execution once it has finished. */
  execution?: Execution;
  /** The version the run saved, from its execution. */
  version?: number;
  /** The latest plan, when it is not confirmed as this run's. */
  latest?: { version: number; executionId: string };
  message?: string;
  lostAt?: LostAt;
  /** Whether the run is still going on the server, as far as the page knows. */
  timedOut?: boolean;
  /** A check on the run is in progress. */
  checking?: boolean;
  /** For a failed run: the page could not check whether it saved a plan before it failed. */
  saveUnknown?: boolean;
  times: RunTimes;
}

export interface SeatingState {
  status: LoadStatus;
  loadError: string | null;
  event: EventData | null;
  plan: Plan | null;
  /** The run that saved the plan, if the API still has it. */
  planExecution: Execution | null;
  /** How long that run took, and how it was measured. */
  planTiming: RunTiming | null;
  /** For a plan from a late RSVP: the seating of the plan it was built on. */
  previous: Seating | null;
  health: Health | null;
  run: Run | null;
  busy: boolean;
  /** A late RSVP's outcome is unknown: sending another could seat the family twice. */
  rsvpLocked: boolean;
  reload(): void;
  loadSample(): Promise<void>;
  generate(): Promise<void>;
  addLateRsvp(request: RsvpRequest): Promise<boolean>;
  /** Ask again about the run whose outcome is unknown. It never sends the request again. */
  checkAgain(): Promise<void>;
  dismissRun(): void;
}

export interface SeatingOptions {
  /** Poll every this many ms; by default soon at first, then once a second. */
  pollMs?: number | null;
  /** Stop waiting for a run after this long. */
  maxWaitMs?: number;
}

class Stopped extends Error {}
class TimedOut extends Error {}

const now = () => performance.now();

export function useSeating(api: Api, eventId: string, options: SeatingOptions = {}): SeatingState {
  const pollMs = options.pollMs ?? null;
  const maxWaitMs = options.maxWaitMs ?? MAX_WAIT_MS;
  const [status, setStatus] = useState<LoadStatus>('loading');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [event, setEvent] = useState<EventData | null>(null);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [planExecution, setPlanExecution] = useState<Execution | null>(null);
  const [planTiming, setPlanTiming] = useState<RunTiming | null>(null);
  const [previous, setPrevious] = useState<Seating | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  const running = useRef(false);
  const runRef = useRef<Run | null>(null);
  const runCount = useRef(0);
  const shown = useRef<Plan | null>(null);
  /** Every plan this page has shown, by version: the comparison needs the one before. */
  const plans = useRef(new Map<number, Plan>());

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const update = useCallback((next: Run | null) => {
    if (next) {
      const ended = ENDED.includes(next.phase) && !next.checking;
      next = { ...next, times: { ...next.times, ended: ended ? (next.times.ended ?? now()) : undefined } };
    }
    runRef.current = next;
    if (alive.current) setRun(next);
  }, []);

  const executionOf = useCallback(
    async (p: Plan): Promise<Execution | null> => {
      try {
        return await api.getExecution(p.executionId);
      } catch {
        return null; // the attempts and timings are extra: the plan stands without them
      }
    },
    [api],
  );

  /** The seating before a late RSVP's plan: the plan it built on from this page's cache,
   * else rebuilt from the diff API, else from the plan's own diff. */
  const previousOf = useCallback(
    async (p: Plan): Promise<Seating | null> => {
      if (p.kind !== 'rsvp' || p.parentVersion === null) return null;
      const cached = plans.current.get(p.parentVersion);
      if (cached) return cached.assignments;
      try {
        const { diff } = await api.getDiff(eventId, p.parentVersion, p.version);
        return previousSeating(p.assignments, diff);
      } catch {
        return p.diff ? previousSeating(p.assignments, { ...p.diff, removed: [] }) : null;
      }
    },
    [api, eventId],
  );

  /** Show a plan and the event it seats, with what the panels need beside it. */
  const show = useCallback(
    async (p: Plan | null, e: EventData, known: Execution | null, measured: RunTiming | null) => {
      const [execution, before] = p ? await Promise.all([known ?? executionOf(p), previousOf(p)]) : [null, null];
      if (!alive.current) throw new Stopped();
      if (p) plans.current.set(p.version, p);
      shown.current = p;
      setEvent(e);
      setPlan(p);
      setPlanExecution(execution);
      setPlanTiming(measured ?? (execution ? serverTiming(execution.startedAt, execution.finishedAt) : null));
      setPrevious(before);
    },
    [executionOf, previousOf],
  );

  const load = useCallback(async () => {
    setStatus('loading');
    setLoadError(null);
    api.health().then(
      (h) => alive.current && setHealth(h),
      () => alive.current && setHealth(null),
    );
    try {
      const loaded = await api.getEvent(eventId);
      let latest: Plan | null = null;
      try {
        latest = await api.getLatestPlan(eventId);
      } catch (error) {
        if (!isNotFound(error)) throw error;
      }
      await show(latest, loaded, null, null);
      setStatus('ready');
    } catch (error) {
      if (error instanceof Stopped || !alive.current) return;
      setStatus(isNotFound(error) ? 'missing' : 'error');
      setLoadError(errorMessage(error));
    }
  }, [api, eventId, show]);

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

  /** Ask about an execution until it is no longer RUNNING: soon at first, then once a second.
   * A few failed asks in a row are tolerated; then the error is thrown. */
  const follow = useCallback(
    async (execution: Execution): Promise<Execution> => {
      const started = now();
      let current = execution;
      let failures = 0;
      for (let poll = 0; current.status === 'RUNNING'; poll++) {
        if (now() - started > maxWaitMs) throw new TimedOut();
        // After a failed ask, back off (with jitter, so many pages do not ask in step).
        const backoff = failures > 0 ? Math.min(POLL_MS * 2 ** failures, 8_000) * (0.5 + Math.random() / 2) : null;
        await wait(pollMs ?? backoff ?? POLL_SCHEDULE_MS[poll] ?? POLL_MS);
        try {
          current = await api.getExecution(current.executionId);
          failures = 0;
        } catch (error) {
          failures += 1;
          if (!outcomeUnknown(error) || failures >= MAX_POLL_FAILURES) throw error;
        }
      }
      return current;
    },
    [api, pollMs, maxWaitMs, wait],
  );

  /** Load the plan a finished run saved, and check that it is the latest plan: the same
   * execution and the same version. Only then is the run "saved". */
  const fetchSaved = useCallback(
    async (succeeded: Run): Promise<boolean> => {
      const done = succeeded.execution!;
      const expected = done.result?.version ?? succeeded.version;
      let latest: Plan;
      try {
        const [p, e] = await Promise.all([api.getLatestPlan(eventId), api.getEvent(eventId)]);
        latest = p;
        const ours = p.executionId === done.executionId;
        const measured = succeeded.times.finished !== undefined && ours ? browserTiming((succeeded.times.finished - succeeded.times.started) / 1000) : null;
        await show(p, e, ours ? done : null, measured);
      } catch (error) {
        if (error instanceof Stopped || !alive.current) throw new Stopped();
        update({ ...succeeded, phase: 'unknown', lostAt: 'load', checking: false, message: errorMessage(error) });
        return false;
      }
      const verified = latest.executionId === done.executionId && latest.version === expected;
      update({
        ...succeeded,
        phase: verified ? 'saved' : 'unverified',
        lostAt: undefined,
        checking: false,
        message: undefined,
        latest: { version: latest.version, executionId: latest.executionId },
        times: { ...succeeded.times, loaded: now() },
      });
      return verified;
    },
    [api, eventId, show, update],
  );

  /** After a run FAILED: the latest plan if this run saved it, 'no' if it did not, or
   * 'unknown' if the page could not ask. */
  const savedBy = useCallback(
    async (done: Execution): Promise<Plan | 'no' | 'unknown'> => {
      try {
        const latest = await api.getLatestPlan(eventId);
        return latest.executionId === done.executionId ? latest : 'no';
      } catch (error) {
        return isNotFound(error) ? 'no' : 'unknown';
      }
    },
    [api, eventId],
  );

  /** Follow an accepted run to its end, then show what it saved. */
  const settle = useCallback(
    async (accepted: Run, execution: Execution): Promise<boolean> => {
      let done: Execution;
      try {
        done = await follow(execution);
      } catch (error) {
        if (error instanceof Stopped) throw error;
        const timedOut = error instanceof TimedOut;
        update({
          ...accepted,
          phase: 'unknown',
          lostAt: 'follow',
          timedOut,
          checking: false,
          message: timedOut
            ? `The run was still going after ${maxWaitMs >= 1000 ? `${Math.round(maxWaitMs / 1000)} s` : `${maxWaitMs} ms`}, so the page stopped waiting.`
            : errorMessage(error),
        });
        return false;
      }
      const times = { ...accepted.times, finished: now() };
      if (done.status === 'FAILED' || !done.result) {
        // A run can fail after its save went through (the save step's answer was lost): only
        // the latest plan can tell. Never report "nothing was saved" without checking.
        const saved = await savedBy(done);
        if (typeof saved === 'object') {
          const found: Run = {
            ...accepted,
            phase: 'loading',
            execution: { ...done, result: null },
            version: saved.version,
            checking: false,
            lostAt: undefined,
            message: `The server reported an error at the end of the run, but the run did save plan version ${saved.version}.`,
            times,
          };
          update(found);
          const verified = await fetchSaved(found);
          if (verified) update({ ...runRef.current!, message: found.message });
          return verified;
        }
        update({
          ...accepted,
          phase: 'failed',
          execution: done,
          checking: false,
          lostAt: undefined,
          saveUnknown: saved === 'unknown',
          message: done.error ?? 'The run ended without a plan.',
          times,
        });
        return false;
      }
      const succeeded: Run = {
        ...accepted,
        phase: 'loading',
        execution: done,
        version: done.result.version,
        checking: false,
        lostAt: undefined,
        timedOut: undefined,
        message: undefined,
        times,
      };
      update(succeeded);
      return fetchSaved(succeeded);
    },
    [follow, fetchSaved, maxWaitMs, savedBy, update],
  );

  /** Send the request that starts a run, then follow it. */
  const start = useCallback(
    async (first: Run, post: () => Promise<Execution>): Promise<boolean> => {
      let execution: Execution;
      try {
        execution = await post();
      } catch (error) {
        if (!alive.current) throw new Stopped();
        const unknown = outcomeUnknown(error);
        update({ ...first, phase: unknown ? 'unknown' : 'refused', lostAt: unknown ? 'start' : undefined, message: errorMessage(error) });
        return false;
      }
      const accepted: Run = {
        ...first,
        phase: 'optimizing',
        executionId: execution.executionId,
        attempts: Number(execution.input.attempts) || first.attempts,
        times: { ...first.times, accepted: now() },
      };
      update(accepted);
      return settle(accepted, execution);
    },
    [settle, update],
  );

  /** One run at a time: a second click while one is going does nothing. */
  const exclusive = useCallback(
    async <T,>(fallback: T, work: () => Promise<T>): Promise<T> => {
      if (running.current) return fallback;
      running.current = true;
      setBusy(true);
      try {
        return await work();
      } catch (error) {
        if (error instanceof Stopped || !alive.current) return fallback;
        const current = runRef.current;
        if (current) update({ ...current, phase: 'unknown', lostAt: current.executionId ? 'follow' : 'start', checking: false, message: errorMessage(error) });
        return fallback;
      } finally {
        running.current = false;
        if (alive.current) setBusy(false);
      }
    },
    [update],
  );

  const firstRun = useCallback(
    (kind: Run['kind'], attempts: number, partyName?: string): Run => ({
      id: ++runCount.current,
      kind,
      phase: 'preparing',
      attempts,
      partyName,
      baseVersion: shown.current?.version ?? null,
      times: { started: now() },
    }),
    [],
  );

  const generate = useCallback(
    () =>
      exclusive(undefined, async () => {
        const first = firstRun('solve', SOLVE_ATTEMPTS);
        update(first);
        await start(first, () => api.startSolve(eventId, { attempts: SOLVE_ATTEMPTS, seconds: SOLVE_SECONDS }));
      }),
    [api, eventId, exclusive, firstRun, start, update],
  );

  const addLateRsvp = useCallback(
    (request: RsvpRequest) =>
      exclusive(false, async () => {
        const last = runRef.current;
        if (last?.kind === 'rsvp' && last.phase === 'unknown') return false; // could seat the family twice
        const first = firstRun('rsvp', RSVP_ATTEMPTS, request.party);
        update(first);
        return start(first, () => api.startRsvp(eventId, { ...request, attempts: RSVP_ATTEMPTS, seconds: RSVP_SECONDS }));
      }),
    [api, eventId, exclusive, firstRun, start, update],
  );

  /** After losing the answer to the request itself: is there a plan newer than the one
   * shown when it was sent? The page cannot tie it to the request, which never got an id. */
  const findNewPlan = useCallback(
    async (lost: Run) => {
      let latest: Plan | null = null;
      try {
        latest = await api.getLatestPlan(eventId);
      } catch (error) {
        if (!isNotFound(error)) {
          update({ ...lost, checking: false, message: errorMessage(error) });
          return;
        }
      }
      if (!latest || (lost.baseVersion !== null && latest.version <= lost.baseVersion)) {
        update({
          ...lost,
          checking: false,
          message:
            'No newer plan has been saved. If the request reached the server, its run may still be going: check ' +
            'again in a few seconds. If no new plan appears, the request did not get through and can be sent again.',
        });
        return;
      }
      const updated = await api.getEvent(eventId);
      await show(latest, updated, null, null);
      const same = latest.kind === lost.kind && (lost.kind === 'solve' || latest.party?.name === lost.partyName);
      const what = latest.kind === 'rsvp' ? `a late RSVP for “${latest.party?.name ?? 'a party'}”` : 'a new seating plan';
      update({
        ...lost,
        phase: 'unverified',
        checking: false,
        lostAt: undefined,
        version: undefined,
        latest: { version: latest.version, executionId: latest.executionId },
        message:
          `A newer plan, version ${latest.version}, has been saved: ${what}` +
          (same ? ', as this request asked. ' : ', which is not what this request asked. ') +
          'The page cannot confirm that this request saved it, because its answer was lost.',
      });
    },
    [api, eventId, show, update],
  );

  const checkAgain = useCallback(
    () =>
      exclusive(undefined, async () => {
        const current = runRef.current;
        if (!current) return;
        update({ ...current, checking: true });
        if (current.phase === 'unknown' && current.lostAt === 'follow' && current.executionId) {
          // the same execution, asked about again: the request is not sent again
          let execution: Execution;
          try {
            execution = await api.getExecution(current.executionId);
          } catch (error) {
            update({ ...current, checking: false, message: errorMessage(error) });
            return;
          }
          const resumed: Run = { ...current, phase: 'optimizing', checking: false, lostAt: undefined, timedOut: undefined, message: undefined };
          update(resumed);
          await settle(resumed, execution);
        } else if ((current.lostAt === 'load' || current.phase === 'unverified') && current.execution) {
          await fetchSaved({ ...current, phase: 'loading', checking: false });
        } else if (current.lostAt === 'start' || current.phase === 'unverified') {
          await findNewPlan(current);
        } else {
          update({ ...current, checking: false });
        }
      }),
    [api, exclusive, fetchSaved, findNewPlan, settle, update],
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
  const dismissRun = useCallback(() => {
    if (!running.current) update(null);
  }, [update]);

  const rsvpLocked = run !== null && run.kind === 'rsvp' && run.phase === 'unknown';

  return {
    status,
    loadError,
    event,
    plan,
    planExecution,
    planTiming,
    previous,
    health,
    run,
    busy,
    rsvpLocked,
    reload,
    loadSample,
    generate,
    addLateRsvp,
    checkAgain,
    dismissRun,
  };
}
