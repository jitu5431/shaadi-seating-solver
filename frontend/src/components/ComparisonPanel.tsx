import { formatShare, summarize, type RsvpComparison } from '../comparison';
import { plural } from '../plan';
import { Icon, type IconName } from './Icon';

interface Props {
  comparison: RsvpComparison;
  /** Why the late family needed existing guests to move, when the data says so. */
  reasons: string[];
  onShowAffected(): void;
}

const TONE_ICON: Record<'good' | 'info' | 'bad', IconName> = { good: 'check', info: 'info', bad: 'alert' };

/** The result of a late RSVP, before and after: how much of the existing seating stayed,
 * who moved where, and where the new guests sit. Every number comes from the two plans. */
export function ComparisonPanel({ comparison: c, reasons, onShowAffected }: Props) {
  const summary = summarize(c);
  const preserved = formatShare(c.unchanged, c.stillAttending);
  const movedShare = formatShare(c.moved.length, c.stillAttending);
  const stayedWidth = c.stillAttending > 0 ? (c.unchanged / c.stillAttending) * 100 : 0;
  const success = c.hardViolations === 0 && c.rulesHold && c.added.length > 0;

  return (
    <section className="panel comparison" aria-labelledby="comparison-title" data-testid="comparison">
      <div className="comparison-head">
        <h2 id="comparison-title" tabIndex={-1}>
          {success ? 'Late RSVP accommodated' : 'Late RSVP result'}
          {c.partyName && <span className="comparison-party">{c.partyName}</span>}
        </h2>
        <p className="comparison-versions">
          Plan version {c.previousVersion} <Icon name="arrow" />
          <span className="sr-only">to</span> version {c.currentVersion}
        </p>
      </div>

      <div className="comparison-hero">
        <p className="hero-figure" data-testid="preserved">
          <span className="hero-number">{preserved}</span>
          <span className="hero-label">Existing seating preserved</span>
        </p>
        <ul className="hero-stats" aria-label="The change in numbers">
          <li data-stat="added">
            <span className="hero-stat-value">+{c.added.length}</span>
            <span className="hero-stat-label">New guests seated</span>
          </li>
          <li data-stat="unchanged">
            <span className="hero-stat-value">{c.unchanged}</span>
            <span className="hero-stat-label">Guests unchanged</span>
          </li>
          <li data-stat="moved">
            <span className="hero-stat-value">{c.moved.length}</span>
            <span className="hero-stat-label">Guests relocated</span>
          </li>
          <li data-stat="protected" data-ok={c.protectedMoved === 0}>
            <span className="hero-stat-value">{c.protectedMoved}</span>
            <span className="hero-stat-label">Protected guests moved</span>
          </li>
          <li data-stat="violations" data-ok={c.hardViolations === 0}>
            <span className="hero-stat-value">{c.hardViolations}</span>
            <span className="hero-stat-label">Hard violations</span>
          </li>
        </ul>
      </div>

      {c.stillAttending > 0 && (
        <figure className="stay-bar-figure">
          <div className="stay-bar" aria-hidden="true">
            <span className="stay-bar-stayed" style={{ flexBasis: `${stayedWidth}%` }} />
            {c.moved.length > 0 && <span className="stay-bar-moved" style={{ flexBasis: `${100 - stayedWidth}%` }} />}
          </div>
          <figcaption className="stay-bar-caption">
            <span className="key-item">
              <span className="key key-stayed" aria-hidden="true" /> {c.unchanged} stayed at their table ({preserved})
            </span>{' '}
            <span className="key-item">
              <span className="key key-moved" aria-hidden="true" /> {c.moved.length} moved ({movedShare})
            </span>{' '}
            <span>out of {plural(c.stillAttending, 'guest')} seated before the RSVP</span>
          </figcaption>
        </figure>
      )}

      <p className="comparison-headline">{summary.headline}</p>
      <ul className="statements" aria-label="What the change means">
        {summary.statements.map((s) => (
          <li key={s.text} data-tone={s.tone}>
            <Icon name={TONE_ICON[s.tone]} className="statement-icon" />
            {s.text}
          </li>
        ))}
        <li data-tone={c.partyTables.length > 1 ? 'info' : 'good'}>
          <Icon name={c.partyTables.length > 1 ? 'info' : 'check'} className="statement-icon" />
          {summary.placement}
        </li>
        {reasons.map((reason) => (
          <li key={reason} data-tone="info">
            <Icon name="info" className="statement-icon" />
            {reason}
          </li>
        ))}
      </ul>

      <div className="comparison-lists">
        <section aria-labelledby="moved-title">
          <h3 id="moved-title">Relocated guests ({c.moved.length})</h3>
          {c.moved.length > 0 ? (
            <ul className="move-list" aria-label="Moved guests">
              {c.moved.map((m) => (
                <li key={m.guest} className="move" data-guest={m.guest}>
                  <span className="move-name">
                    {m.name} <span className="move-id">{m.guest}</span>
                  </span>
                  <span className="move-route" aria-hidden="true">
                    {m.from} <Icon name="arrow" /> {m.to}
                  </span>
                  <span className="sr-only">
                    , from {m.from} to {m.to}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No existing guest had to move.</p>
          )}
        </section>
        <section aria-labelledby="added-title">
          <h3 id="added-title">New guests ({c.added.length})</h3>
          <ul className="move-list" aria-label="Newly seated guests">
            {c.added.map((a) => (
              <li key={a.guest} className="move" data-guest={a.guest}>
                <span className="move-name">
                  {a.name} <span className="move-id">{a.guest}</span>
                </span>
                <span className="move-route">{a.table}</span>
              </li>
            ))}
          </ul>
        </section>
      </div>

      <details className="comparison-numbers">
        <summary>All numbers</summary>
        <table className="numbers-table">
          <caption className="sr-only">The late RSVP in numbers</caption>
          <tbody>
            <Row label="Guests seated before" value={c.originalGuests} />
            <Row label="Guests seated after" value={c.updatedGuests} />
            <Row label="Newly seated guests" value={c.added.length} />
            {c.removed > 0 && <Row label="Guests no longer in the plan" value={c.removed} />}
            <Row label="Existing guests moved" value={c.moved.length} />
            <Row label="Existing guests unchanged" value={c.unchanged} />
            <Row label="Existing seating preserved" value={`${preserved} (${c.unchanged} of ${c.stillAttending})`} />
            <Row label="Elders moved" value={c.eldersMoved} />
            <Row label="Wheelchair users moved" value={c.wheelchairUsersMoved} />
            <Row label="Protected guests moved (each counted once)" value={c.protectedMoved} />
            <Row label="Hard violations after the repair" value={c.hardViolations} />
            <Row label="Plan versions" value={`from ${c.previousVersion} to ${c.currentVersion}`} />
            <Row label="How the backend seated the family" value={c.stage} />
          </tbody>
        </table>
      </details>

      <div className="comparison-actions">
        <button type="button" className="secondary" onClick={onShowAffected}>
          Show the affected tables on the floor plan
        </button>
      </div>
    </section>
  );
}

function Row({ label, value }: { label: string; value: string | number }) {
  return (
    <tr>
      <th scope="row">{label}</th>
      <td>{value}</td>
    </tr>
  );
}
