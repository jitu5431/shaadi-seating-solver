import { plural } from '../plan';
import type { Run } from '../useSeating';

const STEPS = ['preparing', 'solving', 'choosing', 'saved'] as const;
type Step = (typeof STEPS)[number];

/** The steps of a solve or a late RSVP, ticked off as the run goes. */
export function RunProgress({ run }: { run: Run }) {
  const labels: Record<Step, string> = {
    preparing: 'Preparing',
    solving: run.attempts ? `Solving ${plural(run.attempts, 'attempt')} in parallel` : 'Solving',
    choosing: 'Choosing the best',
    saved: run.version ? `Saved as plan version ${run.version}` : 'Saved',
  };
  const current = STEPS.indexOf(run.phase as Step);
  const title = run.kind === 'solve' ? 'Generating the seating plan' : `Seating the late RSVP: ${run.partyName ?? ''}`;
  return (
    <section className="progress" aria-label={title} data-phase={run.phase}>
      <h2 className="progress-title">{title}</h2>
      <ol className="steps">
        {STEPS.map((step, i) => {
          const state = run.phase === 'saved' || i < current ? 'done' : i === current ? 'active' : 'todo';
          return (
            <li key={step} className="step" data-state={state} aria-current={state === 'active' ? 'step' : undefined}>
              <span className="step-icon" aria-hidden="true">
                {state === 'done' ? '✓' : ''}
              </span>
              <span className="step-label">{labels[step]}</span>
              <span className="sr-only">{state === 'done' ? ' (done)' : state === 'active' ? ' (in progress)' : ''}</span>
            </li>
          );
        })}
      </ol>
      {run.phase === 'saved' && run.score !== undefined && (
        <p className="progress-note">Total penalty of the saved plan: {run.score} (lower is better).</p>
      )}
    </section>
  );
}
