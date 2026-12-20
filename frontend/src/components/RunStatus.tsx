import { useEffect, useState } from 'react';
import { browserTiming, formatScore, formatSeconds, parallelEvidence, plural } from '../plan';
import type { Health } from '../types';
import type { Run } from '../useSeating';
import { Icon } from './Icon';

const STAGES = ['preparing', 'optimizing', 'loading', 'saved'] as const;
type Stage = (typeof STAGES)[number];
type StageState = 'done' | 'active' | 'todo' | 'failed' | 'unknown';

/** Where each stage stands, from the run's phase. */
function stageStates(run: Run): Record<Stage, StageState> {
  const at = (done: number, last: StageState): Record<Stage, StageState> =>
    Object.fromEntries(STAGES.map((s, i) => [s, i < done ? 'done' : i === done ? last : 'todo'])) as Record<Stage, StageState>;
  switch (run.phase) {
    case 'preparing':
      return at(0, 'active');
    case 'optimizing':
      return at(1, 'active');
    case 'loading':
      return at(2, 'active');
    case 'saved':
      return at(4, 'done');
    case 'refused':
      return at(0, 'failed');
    case 'failed':
      return at(1, 'failed');
    case 'unverified':
      return at(3, 'unknown');
    case 'unknown':
      return at(run.lostAt === 'start' ? 0 : run.lostAt === 'load' ? 2 : 1, 'unknown');
  }
}

/** Seconds between two marks, or from the first mark until now. */
function span(from: number | undefined, to: number | undefined, now: number): number | null {
  if (from === undefined) return null;
  return ((to ?? now) - from) / 1000;
}

function useNow(ticking: boolean): number {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    if (!ticking) return;
    const timer = setInterval(() => setNow(performance.now()), 100);
    return () => clearInterval(timer);
  }, [ticking]);
  return ticking ? now : performance.now();
}

const ACTIVE: Run['phase'][] = ['preparing', 'optimizing', 'loading'];

export function environmentLabel(health: Health | null): string | null {
  if (health?.workflow === 'aws') return 'the API on AWS (Step Functions)';
  if (health?.workflow === 'local') return 'the local API (solver processes on the API’s computer)';
  return null;
}

interface Props {
  run: Run;
  health: Health | null;
  hasPlan: boolean;
  busy: boolean;
  onCheckAgain(): void;
  onDismiss(): void;
}

/** A run as the page sees it: the stages it has passed, with measured times, then how it
 * ended and what can be done next. Nothing here is estimated: the API reports only
 * RUNNING, SUCCEEDED or FAILED, and the times are measured in this browser. */
export function RunStatus({ run, health, hasPlan, busy, onCheckAgain, onDismiss }: Props) {
  const active = ACTIVE.includes(run.phase) || run.checking === true;
  const now = useNow(active);
  const states = stageStates(run);
  const t = run.times;
  const durations: Record<Stage, number | null> = {
    preparing: span(t.started, t.accepted, now),
    optimizing: span(t.accepted, t.finished, now),
    loading: span(t.finished, t.loaded, now),
    saved: null,
  };
  const labels: Record<Stage, string> = {
    preparing: 'Preparing request',
    optimizing: `Optimizing seating — ${plural(run.attempts, 'attempt')}`,
    loading: 'Loading saved seating plan',
    // Named only once the page has checked that the plan it shows is the one this run saved.
    saved: run.phase === 'saved' && run.version !== undefined ? `Saved as plan version ${run.version}` : 'Saved as a new plan version',
  };
  const elapsed = ((active ? now : (t.ended ?? now)) - t.started) / 1000;
  const title = run.kind === 'solve' ? 'Generating the seating plan' : `Seating the late RSVP: ${run.partyName ?? ''}`;
  const where = environmentLabel(health);
  const current = STAGES.find((s) => states[s] === 'active');

  return (
    <section className="run" aria-label={title} data-phase={run.phase} data-kind={run.kind}>
      <div className="run-head">
        <h2 className="run-title">{title}</h2>
        <p className="run-elapsed">
          <span className="run-elapsed-label">Elapsed</span> <span className="run-elapsed-value">{formatSeconds(elapsed)}</span>
        </p>
      </div>
      <ol className="steps">
        {STAGES.map((stage) => {
          const state = states[stage];
          const seconds = durations[stage];
          return (
            <li key={stage} className="step" data-stage={stage} data-state={state} aria-current={state === 'active' ? 'step' : undefined}>
              <span className="step-icon" aria-hidden="true">
                {state === 'done' && <Icon name="check" />}
                {state === 'failed' && <Icon name="cross" />}
                {state === 'unknown' && <Icon name="question" />}
              </span>
              <span className="step-label">{labels[stage]}</span>
              {seconds !== null && (state === 'done' || state === 'active') && <span className="step-time">{formatSeconds(seconds)}</span>}
              <span className="sr-only">
                {state === 'done' ? ' (done)' : state === 'active' ? ' (in progress)' : state === 'failed' ? ' (failed)' : state === 'unknown' ? ' (outcome unknown)' : ''}
              </span>
            </li>
          );
        })}
      </ol>
      <p className="sr-only" role="status">
        {current ? labels[current] : run.phase === 'saved' ? labels.saved : ''}
      </p>
      {where && <p className="run-where">Times measured in this browser, using {where}.</p>}
      <Outcome run={run} hasPlan={hasPlan} busy={busy} onCheckAgain={onCheckAgain} onDismiss={onDismiss} />
    </section>
  );
}

function Outcome({ run, hasPlan, busy, onCheckAgain, onDismiss }: Omit<Props, 'health'>) {
  const party = run.partyName ? `“${run.partyName}”` : 'the late party';
  const dismiss = (
    <button type="button" className="secondary" onClick={onDismiss} disabled={busy}>
      Dismiss
    </button>
  );
  const check = (label: string) => (
    <button type="button" className="primary" onClick={onCheckAgain} disabled={busy}>
      {run.checking ? 'Checking…' : label}
    </button>
  );

  switch (run.phase) {
    case 'preparing':
    case 'optimizing':
    case 'loading':
      return null;

    case 'saved': {
      const result = run.execution?.result;
      const seconds = t(run);
      const proof = result && seconds !== null ? parallelEvidence(result.attempts, browserTiming(seconds)) : null;
      return (
        <div className="outcome" data-outcome="saved">
          <p className="outcome-title">
            <Icon name="check" className="outcome-icon" />
            {run.kind === 'solve'
              ? result
                ? `Saved as plan version ${run.version}. Total soft penalty ${formatScore(result.score)} (lower is better).`
                : `Saved as plan version ${run.version}.`
              : `Saved as plan version ${run.version}: ${party} is seated. The comparison with version ${run.baseVersion} is below.`}
          </p>
          {run.message && <p className="outcome-note">{run.message}</p>}
          {proof && (
            <p className="outcome-note">
              The {proof.attempts} attempts ran in parallel: their solver times add up to {formatSeconds(proof.solverSeconds)}, but the
              whole run took {formatSeconds(proof.runSeconds)}.
            </p>
          )}
          {dismiss}
        </div>
      );
    }

    case 'failed':
      return (
        <div className="outcome outcome-bad" role="alert" data-outcome="failed">
          <h3>
            <Icon name="cross" className="outcome-icon" />
            {run.kind === 'solve' ? 'The run ended without a seating plan' : `${capitalise(party)} could not be seated`}
          </h3>
          <p className="failure-reason">{run.message}</p>
          <p>
            {run.saveUnknown
              ? 'The page could not check whether anything was saved: reload the page to see the latest plan before trying again.'
              : hasPlan
                ? 'Nothing was saved: the previous plan is unchanged.'
                : 'Nothing was saved.'}
          </p>
          <p className="muted">
            {run.kind === 'solve'
              ? 'Change the event as the message says, then generate the plan again.'
              : 'Check the party, or free up the space the message names, then send the RSVP again.'}
          </p>
          {dismiss}
        </div>
      );

    case 'refused':
      return (
        <div className="outcome outcome-bad" role="alert" data-outcome="refused">
          <h3>
            <Icon name="cross" className="outcome-icon" />
            {run.kind === 'solve' ? 'The request to generate a plan was refused' : `The late RSVP for ${party} was not accepted`}
          </h3>
          <p className="failure-reason">{run.message}</p>
          <p>Nothing was started, and nothing was saved.</p>
          {dismiss}
        </div>
      );

    case 'unknown': {
      const heading =
        run.lostAt === 'start'
          ? 'No answer to the request'
          : run.lostAt === 'load'
            ? 'The plan was saved, but could not be loaded'
            : run.timedOut
              ? 'Still waiting for the run'
              : 'Lost contact while the run was going';
      const explanation =
        run.lostAt === 'start'
          ? 'The request may or may not have reached the server, so the page cannot tell whether a run started. This does not mean that nothing was saved.'
          : run.lostAt === 'load'
            ? `The run finished and saved plan version ${run.version} (execution ${run.executionId}), but loading it failed.`
            : `The server accepted the run (execution ${run.executionId}). It may still finish: a long wait or a lost connection does not mean that the event cannot be seated. Checking asks about the same run; the request is not sent again.`;
      return (
        <div className="outcome outcome-warn" role="alert" data-outcome="unknown">
          <h3>
            <Icon name="question" className="outcome-icon" />
            {heading}
          </h3>
          <p>{explanation}</p>
          {run.message && <p className="failure-reason">{run.message}</p>}
          {run.kind === 'rsvp' && run.lostAt !== 'load' && (
            <p className="muted">Until this is settled, the late RSVP form is locked, so {party} cannot be added twice.</p>
          )}
          <div className="outcome-actions">
            {check(run.lostAt === 'start' ? 'Check for a new plan' : run.lostAt === 'load' ? 'Load the saved plan' : 'Check status again')}
            {dismiss}
          </div>
        </div>
      );
    }

    case 'unverified':
      return (
        <div className="outcome outcome-warn" role="alert" data-outcome="unverified">
          <h3>
            <Icon name="question" className="outcome-icon" />
            Not confirmed
          </h3>
          <p>
            {run.message ??
              `The run saved plan version ${run.version} (execution ${run.executionId}), but the latest plan is version ` +
                `${run.latest?.version} (execution ${run.latest?.executionId}). The page shows the latest plan, which is not confirmed as this run's result.`}
          </p>
          <div className="outcome-actions">
            {check('Check again')}
            {dismiss}
          </div>
        </div>
      );
  }
}

/** The run's measured length, from the request until it was seen finished. */
function t(run: Run): number | null {
  return run.times.finished === undefined ? null : (run.times.finished - run.times.started) / 1000;
}

function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
