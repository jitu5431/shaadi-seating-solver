import { useId, type ReactNode } from 'react';
import { attemptStats, formatPercent, formatScore, plural } from '../plan';
import type { AttemptSummary, Plan } from '../types';

interface Props {
  plan: Plan | null;
  /** The attempts of the run that saved the plan, if known. */
  attempts: AttemptSummary[] | null;
}

function Tile({ label, value, note, status }: { label: string; value: ReactNode; note?: ReactNode; status?: 'good' | 'bad' }) {
  const id = useId();
  return (
    <div className="tile" role="group" aria-labelledby={id} data-status={status}>
      <p className="tile-label" id={id}>
        {label}
      </p>
      <p className="tile-value">
        {status && (
          <span className="tile-status" aria-hidden="true">
            {status === 'good' ? '✓' : '✗'}
          </span>
        )}
        <span className="tile-number">{value}</span>
      </p>
      {note && <p className="tile-note">{note}</p>}
    </div>
  );
}

function number(metrics: Plan['metrics'], key: string): number | null {
  const value = metrics[key];
  return typeof value === 'number' ? value : null;
}

/** How good the plan is: hard violations, elders' warmth, families kept together and the
 * total penalty, then how the parallel attempts compared. */
export function MetricsPanel({ plan, attempts }: Props) {
  if (!plan) {
    return (
      <section className="panel metrics" aria-labelledby="metrics-title">
        <h2 id="metrics-title">Plan quality</h2>
        <p className="muted">No seating plan yet. Press Generate seating plan to make one.</p>
      </section>
    );
  }
  const m = plan.metrics;
  const warmth = number(m, 'elder_warmth_penalty');
  const split = number(m, 'party_split_penalty');
  const balance = number(m, 'seat_imbalance_penalty');
  const breakdown =
    warmth !== null && split !== null && balance !== null
      ? `Elder warmth ${warmth} + family split ${split} + seat balance ${balance}. Lower is better.`
      : 'Lower is better.';
  return (
    <section className="panel metrics" aria-labelledby="metrics-title">
      <h2 id="metrics-title">
        Plan quality <span className="heading-note">version {plan.version}</span>
      </h2>
      <div className="tiles">
        <Tile
          label="Hard violations"
          value={m.hard_violations}
          status={m.hard_violations === 0 ? 'good' : 'bad'}
          note={m.hard_violations === 0 ? 'Every hard rule holds.' : 'Some hard rules are broken.'}
        />
        <Tile
          label="Elders at warm tables"
          value={`${m.elders_at_warm} of ${m.elders_total}`}
          note={`${m.elders_at_normal} at normal tables, ${m.elders_at_draughty} in the draught.`}
        />
        <Tile
          label="Families kept together"
          value={formatPercent(m.parties_kept_together_pct)}
          note={`${m.parties_kept_together} of ${m.parties_total} parties sit at one table.`}
        />
        <Tile label="Total penalty" value={formatScore(plan.score)} note={breakdown} />
      </div>
      {attempts && attempts.length > 0 && <Attempts attempts={attempts} kept={plan.attempt} />}
    </section>
  );
}

function Attempts({ attempts, kept }: { attempts: AttemptSummary[]; kept: number }) {
  const stats = attemptStats(attempts);
  const show = (value: number | null) => (value === null ? '–' : formatScore(value));
  return (
    <section className="attempts" aria-labelledby="attempts-title">
      <h3 id="attempts-title">Attempts compared</h3>
      <p className="muted">
        {plural(stats.count, 'attempt')} ran in parallel, each from its own seed, and the best was kept. Total
        penalty, lower is better.
        {stats.failed > 0 && ` ${plural(stats.failed, 'attempt')} found no valid plan.`}
      </p>
      <div className="tiles tiles-small">
        <Tile label="Best" value={show(stats.best)} />
        <Tile label="Median" value={show(stats.median)} />
        <Tile label="Worst" value={show(stats.worst)} />
      </div>
      <details className="attempt-details">
        <summary>Every attempt</summary>
        <table className="attempt-table">
          <thead>
            <tr>
              <th scope="col">Attempt</th>
              <th scope="col">Seed</th>
              <th scope="col">Penalty</th>
            </tr>
          </thead>
          <tbody>
            {attempts.map((a) => (
              <tr key={a.attempt} data-kept={a.attempt === kept || undefined}>
                <td>
                  {a.attempt + 1}
                  {a.attempt === kept && <span className="kept"> (kept)</span>}
                </td>
                <td>{a.seed}</td>
                <td>{a.score === null ? 'no valid plan' : formatScore(a.score)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </section>
  );
}
