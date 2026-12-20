import type { EventData } from '../types';

interface Props {
  eventId: string;
  event: EventData | null;
}

/** The page title and the event in four numbers. */
export function EventHeader({ eventId, event }: Props) {
  const stats: [string, number | undefined][] = [
    ['Guests', event?.guests.length],
    ['Tables', event?.tables.length],
    ['Elders', event?.guests.filter((g) => g.is_elder).length],
    ['Wheelchair users', event?.guests.filter((g) => g.uses_wheelchair).length],
  ];
  return (
    <header className="app-header">
      <div className="brand">
        <h1>Shaadi Seating Solver</h1>
        <p className="event-name">
          Winter wedding seating · event <strong>{eventId}</strong>
        </p>
      </div>
      <ul className="event-stats" aria-label="The event in numbers">
        {stats.map(([label, value]) => (
          <li key={label} className="event-stat">
            <span className="event-stat-value">{value ?? '–'}</span>
            <span className="event-stat-label">{label}</span>
          </li>
        ))}
      </ul>
    </header>
  );
}
