import { joinTables, plural, type LateChange } from '../plan';

/** What the last late RSVP changed: how many seated guests moved, and each move. */
export function ChangesPanel({ change }: { change: LateChange | null }) {
  if (!change) {
    return (
      <section className="panel changes" aria-labelledby="changes-title">
        <h2 id="changes-title">Changes</h2>
        <p className="muted">
          After a late RSVP, every seated guest who had to move is listed here and highlighted on the floor plan.
        </p>
      </section>
    );
  }
  return (
    <section className="panel changes" aria-labelledby="changes-title">
      <h2 id="changes-title">Changes for {change.partyName ?? 'the late RSVP'}</h2>
      <p className="changes-headline" data-testid="moved-count">
        {plural(change.movedCount, 'guest')} moved
      </p>
      <p>
        {plural(change.added, 'new guest')} seated at {joinTables(change.tables)}.{' '}
        {change.protectedMoved === 0
          ? 'No elder or wheelchair user was moved.'
          : `${plural(change.protectedMoved, 'elder or wheelchair user', 'elders or wheelchair users')} had to move.`}
      </p>
      {change.moved.length > 0 ? (
        <ul className="move-list" aria-label="Moved guests">
          {change.moved.map((m) => (
            <li key={m.guest} className="move" data-guest={m.guest}>
              <span className="move-name">{m.name}</span>
              <span className="move-route" aria-hidden="true">
                {m.from_table} → {m.to_table}
              </span>
              <span className="sr-only">
                , from {m.from_table} to {m.to_table}
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p>No seated guest had to move.</p>
      )}
      <p className="muted">How it was seated: {change.stage}.</p>
    </section>
  );
}
