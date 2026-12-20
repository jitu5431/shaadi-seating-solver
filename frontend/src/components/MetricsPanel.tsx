import { useId, type ReactNode } from 'react';
import { formatShare, type RsvpComparison } from '../comparison';
import {
  attemptStats,
  describeTiming,
  formatPercent,
  formatScore,
  formatSeconds,
  parallelEvidence,
  plural,
  type RunTiming,
} from '../plan';
import type { AttemptSummary, Execution, Health, Plan } from '../types';
import { Icon } from './Icon';
import { environmentLabel } from './RunStatus';

interface Props {
  plan: Plan | null;
  timing: RunTiming | null;
  /** For a plan from a late RSVP: the change from the plan before. */
  comparison: RsvpComparison | null;
  /** The sample's benchmark penalty, when it applies to this plan. */
  benchmark: number | null;
}

type Status = 'good' | 'bad' | 'warn';

/** "18 of 20": the count in full size, the total smaller, so that the value fits a tile on one
 * line even in a wide font (Linux's DejaVu Sans, Verdana). It still reads "18 of 20". */
function OutOf({ count, total }: { count: number; total: number }) {
  return (
    <>
      {count} <span className="tile-total">of {total}</span>
    </>
  );
}

export function Tile({ label, value, note, status }: { label: string; value: ReactNode; note?: ReactNode; status?: Status }) {
  const id = useId();
  return (
    <div className="tile" role="group" aria-labelledby={id} data-status={status}>
      <p className="tile-label" id={id}>
        {label}
      </p>
      <p className="tile-value">
        {status && (
          <Icon name={status === 'good' ? 'check' : status === 'bad' ? 'cross' : 'alert'} className="tile-status" />
        )}
        <span className="tile-number">{value}</span>
      </p>
      {note && <div className="tile-note">{note}</div>}
    </div>
  );
}

function num(metrics: Plan['metrics'], key: string): number | null {
  const value = metrics[key];
  return typeof value === 'number' ? value : null;
}

/** The three parts of the total soft penalty, when the plan reports them. */
function penaltyParts(plan: Plan): { warmth: number; split: number; balance: number } | null {
  const warmth = num(plan.metrics, 'elder_warmth_penalty');
  const split = num(plan.metrics, 'party_split_penalty');
  const balance = num(plan.metrics, 'seat_imbalance_penalty');
  return warmth !== null && split !== null && balance !== null ? { warmth, split, balance } : null;
}

/** How good the plan is, the most important first. */
export function MetricsPanel({ plan, timing, comparison, benchmark }: Props) {
  if (!plan) {
    return (
      <section className="panel metrics" aria-labelledby="metrics-title">
        <h2 id="metrics-title">Seating quality</h2>
        <p className="muted">No seating plan yet. Press Generate seating plan to make one.</p>
      </section>
    );
  }
  const m = plan.metrics;
  const parts = penaltyParts(plan);
  const breakdown = parts ? `Elder warmth ${parts.warmth} + family split ${parts.split} + seat balance ${parts.balance}.` : null;

  return (
    <section className="panel metrics" aria-labelledby="metrics-title">
      <h2 id="metrics-title">
        Seating quality <span className="heading-note">plan version {plan.version}</span>
      </h2>

      {plan.kind === 'rsvp' && comparison && (
        <div className="tiles tiles-repair" role="group" aria-label="Late RSVP repair">
          <Tile
            label="Seating preserved"
            value={formatShare(comparison.unchanged, comparison.stillAttending)}
            note={`${comparison.unchanged} of ${plural(comparison.stillAttending, 'existing guest')} kept their tables.`}
          />
          <Tile label="Existing guests moved" value={comparison.moved.length} note="Seated guests whose table changed." />
          <Tile
            label="Protected guests moved"
            value={comparison.protectedMoved}
            status={comparison.protectedMoved === 0 ? 'good' : 'warn'}
            note="Elders and wheelchair users, each counted once."
          />
          <Tile
            label="Newly accommodated"
            value={comparison.added.length}
            note={comparison.partyName ? `Guests of ${comparison.partyName}.` : 'Late guests seated.'}
          />
          <Tile label="Hard violations" value={comparison.hardViolations} status={comparison.hardViolations === 0 ? 'good' : 'bad'} />
        </div>
      )}

      <div className="tiles">
        <Tile
          label="Guests seated"
          value={<OutOf count={m.guests_seated} total={m.guests_total} />}
          status={m.guests_seated === m.guests_total ? 'good' : 'bad'}
        />
        {plan.kind === 'solve' && (
          <Tile
            label="Hard violations"
            value={m.hard_violations}
            status={m.hard_violations === 0 ? 'good' : 'bad'}
            note={m.hard_violations === 0 ? 'Every hard rule holds.' : 'Some hard rules are broken.'}
          />
        )}
        <Tile
          label="Elder warmth"
          value={<OutOf count={m.elders_at_warm} total={m.elders_total} />}
          note={`Elders at warm tables; ${m.elders_at_normal} at normal tables, ${m.elders_at_draughty} in the draught.`}
        />
        <Tile
          label="Wheelchair accessibility"
          value={<OutOf count={m.wheelchair_at_accessible} total={m.wheelchair_total} />}
          status={m.wheelchair_at_accessible === m.wheelchair_total ? 'good' : 'bad'}
          note="Wheelchair users at accessible tables."
        />
        <Tile
          label="Families kept together"
          value={<OutOf count={m.parties_kept_together} total={m.parties_total} />}
          note={`${formatPercent(m.parties_kept_together_pct)} of parties sit at one table.`}
        />
        <Tile
          label="Total soft penalty"
          value={formatScore(plan.score)}
          note={
            <>
              {breakdown && <p>{breakdown} Lower is better.</p>}
              {benchmark !== null && (
                <p className="benchmark" data-testid="benchmark">
                  Sample benchmark {benchmark} · this plan {formatScore(plan.score)} · gap {formatScore(plan.score - benchmark)}
                </p>
              )}
            </>
          }
        />
        <Tile
          label="Execution time"
          value={timing ? describeTiming(timing) : '–'}
          note={
            timing
              ? timing.source === 'browser'
                ? 'Measured in this browser, from sending the request until the run was seen finished.'
                : 'From the server’s start and finish times, which are in whole seconds.'
              : 'Not known: the run that saved this plan is no longer listed.'
          }
        />
      </div>
    </section>
  );
}

interface SolverProps {
  plan: Plan;
  /** The run that saved the plan, if the API still has it. */
  execution: Execution | null;
  timing: RunTiming | null;
  benchmark: number | null;
  health: Health | null;
}

/** The technical side, folded: the penalty's parts, the benchmark, where the solver ran and
 * every attempt of the run that saved the plan. */
export function SolverDetails({ plan, execution, timing, benchmark, health }: SolverProps) {
  const parts = penaltyParts(plan);
  const ourRun = execution !== null && execution.executionId === plan.executionId ? (execution.result ?? null) : null;
  return (
    <section className="panel solver" aria-label="Solver details">
      <details className="solver-details">
        <summary>
          Solver details <span className="heading-note">penalty breakdown, attempts and timing</span>
        </summary>
        <div className="solver-body">
          {parts && (
            <dl className="breakdown" aria-label="Penalty breakdown">
              <div>
                <dt>Elder warmth</dt>
                <dd>{parts.warmth}</dd>
              </div>
              <div>
                <dt>Family split</dt>
                <dd>{parts.split}</dd>
              </div>
              <div>
                <dt>Seat balance</dt>
                <dd>{parts.balance}</dd>
              </div>
              <div>
                <dt>Total soft penalty</dt>
                <dd>{formatScore(plan.score)}</dd>
              </div>
            </dl>
          )}
          {benchmark !== null && (
            <p className="muted">
              The benchmark comes from an independent exact optimisation check of the original sample event, with the default
              scoring. It is shown only for that event and scoring. This plan scores {formatScore(plan.score)}, a gap of{' '}
              {formatScore(plan.score - benchmark)}.
            </p>
          )}
          {environmentLabel(health) && <p className="muted">This page uses {environmentLabel(health)}.</p>}
          {ourRun && ourRun.attempts.length > 0 ? (
            plan.kind === 'solve' ? (
              <SolveAttempts attempts={ourRun.attempts} selected={ourRun.bestAttempt} timing={timing} />
            ) : (
              <RsvpAttempts attempts={ourRun.attempts} selected={ourRun.bestAttempt} />
            )
          ) : (
            <p className="muted">The attempts of the run that saved this plan are not available.</p>
          )}
        </div>
      </details>
    </section>
  );
}

function SolveAttempts({ attempts, selected, timing }: { attempts: AttemptSummary[]; selected: number; timing: RunTiming | null }) {
  const stats = attemptStats(attempts);
  const show = (value: number | null) => (value === null ? '–' : formatScore(value));
  const proof = parallelEvidence(attempts, timing);
  return (
    <section className="attempts" aria-labelledby="attempts-title">
      <h3 id="attempts-title">Attempts compared</h3>
      <p className="muted">
        {plural(stats.count, 'attempt')}, each from its own seed. The backend selected attempt {selected + 1}: the lowest total penalty,
        ties going to fewer split families, then more elders at warm tables.
        {stats.failed > 0 && ` ${plural(stats.failed, 'attempt')} found no valid plan.`}
        {proof &&
          ` They ran in parallel: their solver times add up to ${formatSeconds(proof.solverSeconds)}, but the whole run took ` +
            `${proof.runSeconds === timing?.seconds ? '' : 'at most '}${formatSeconds(proof.runSeconds)}.`}
      </p>
      <div className="tiles tiles-small">
        <Tile label="Best" value={show(stats.best)} />
        <Tile label="Median" value={show(stats.median)} />
        <Tile label="Worst" value={show(stats.worst)} />
      </div>
      <table className="attempt-table">
        <caption className="sr-only">Every attempt of the run</caption>
        <thead>
          <tr>
            <th scope="col">Attempt</th>
            <th scope="col">Seed</th>
            <th scope="col">Penalty</th>
            <th scope="col">Elders warm</th>
            <th scope="col">Solver time</th>
          </tr>
        </thead>
        <tbody>
          {attempts.map((a) => {
            const seconds = a.metrics.solve_seconds;
            const warm = a.metrics.elders_at_warm;
            return (
              <tr key={a.attempt} data-selected={a.attempt === selected || undefined}>
                <td>
                  {a.attempt + 1}
                  {a.attempt === selected && <span className="selected-mark"> (selected)</span>}
                </td>
                <td>{a.seed}</td>
                <td>{a.score === null ? 'no valid plan' : formatScore(a.score)}</td>
                <td>{typeof warm === 'number' ? warm : '–'}</td>
                <td>{typeof seconds === 'number' ? formatSeconds(seconds) : '–'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

const PLACEMENT = ['one table', 'two close tables', 'more tables'];

function placement(a: AttemptSummary): string {
  const rank = a.metrics.together_rank;
  const tables = Array.isArray(a.metrics.new_party_tables) ? (a.metrics.new_party_tables as string[]) : [];
  const where = tables.length ? ` (${tables.join(', ')})` : '';
  return typeof rank === 'number' && PLACEMENT[rank] ? `${PLACEMENT[rank]}${where}` : tables.join(', ') || '–';
}

const RANK_KEYS: { key: string; reason: (picked: number, other: number) => string }[] = [
  { key: 'protected_moved', reason: (p, o) => `it moves ${plural(o, 'elder or wheelchair user', 'elders or wheelchair users')} instead of ${p}` },
  { key: 'together_rank', reason: () => 'it places the late family less closely together' },
  { key: 'moved_count', reason: (p, o) => `it moves ${plural(o, 'seated guest')} instead of ${p}` },
];

/** A late RSVP's attempts. The backend does not pick the lowest penalty: it ranks attempts by
 * protected guests moved, then how close together the family sits, then guests moved, and
 * only then the penalty. The table shows the attempt it actually selected. */
function RsvpAttempts({ attempts, selected }: { attempts: AttemptSummary[]; selected: number }) {
  const picked = attempts.find((a) => a.attempt === selected) ?? null;
  const scored = attempts.filter((a) => typeof a.score === 'number');
  const lowest = scored.reduce<AttemptSummary | null>((best, a) => (best === null || a.score! < best.score! ? a : best), null);
  let why: string | null = null;
  if (picked && lowest && lowest.attempt !== picked.attempt && picked.score !== null && lowest.score! < picked.score) {
    const differs = RANK_KEYS.find(({ key }) => lowest.metrics[key] !== picked.metrics[key]);
    if (differs) {
      why =
        `Attempt ${lowest.attempt + 1} has a lower penalty (${formatScore(lowest.score!)}) but ranks lower: ` +
        `${differs.reason(Number(picked.metrics[differs.key]), Number(lowest.metrics[differs.key]))}.`;
    }
  }
  const count = (a: AttemptSummary, key: string) => (typeof a.metrics[key] === 'number' ? String(a.metrics[key]) : '–');
  return (
    <section className="attempts" aria-labelledby="attempts-title">
      <h3 id="attempts-title">Attempts compared</h3>
      <p className="muted">
        {plural(attempts.length, 'attempt')}, each from its own seed. The backend selected attempt {selected + 1}. It ranks attempts by,
        in order: fewest elders and wheelchair users moved; the late family at one table, else at two close tables; fewest seated
        guests moved; then the lowest total penalty.
      </p>
      {why && <p className="attempt-why">{why}</p>}
      <table className="attempt-table">
        <caption className="sr-only">Every attempt of the late RSVP</caption>
        <thead>
          <tr>
            <th scope="col">Attempt</th>
            <th scope="col">Protected moved</th>
            <th scope="col">Family placement</th>
            <th scope="col">Guests moved</th>
            <th scope="col">Penalty</th>
          </tr>
        </thead>
        <tbody>
          {attempts.map((a) => (
            <tr key={a.attempt} data-selected={a.attempt === selected || undefined}>
              <td>
                {a.attempt + 1}
                {a.attempt === selected && <span className="selected-mark"> (selected)</span>}
              </td>
              <td>{count(a, 'protected_moved')}</td>
              <td>{a.score === null ? 'not seated' : placement(a)}</td>
              <td>{count(a, 'moved_count')}</td>
              <td>{a.score === null ? '–' : formatScore(a.score)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}
