import { plural, wheelchairSeats } from '../plan';
import type { EventData, Plan } from '../types';
import { Icon } from './Icon';

/** The product, what it does and who it is for. */
export function EventHeader() {
  return (
    <header className="app-header">
      <div className="brand">
        <svg className="brand-mark" viewBox="0 0 40 40" aria-hidden="true" focusable="false">
          <circle cx="20" cy="20" r="9" />
          {Array.from({ length: 8 }, (_, i) => {
            const a = (i * Math.PI) / 4;
            return <circle key={i} className="brand-seat" cx={20 + 15 * Math.cos(a)} cy={20 + 15 * Math.sin(a)} r="3.2" />;
          })}
        </svg>
        <div>
          <h1>Shaadi Seating Solver</h1>
          <p className="tagline">Seat every guest comfortably, even when plans change.</p>
        </div>
      </div>
      <p className="pitch">
        For wedding organisers: elders stay out of the draught, wheelchair users get accessible tables, families sit together,
        and a late RSVP moves as few seated guests as possible.
      </p>
    </header>
  );
}

interface SummaryProps {
  eventId: string;
  event: EventData;
  plan: Plan | null;
  busy: boolean;
  onGenerate(): void;
  onPrint(): void;
}

/** The event in numbers, from its data, and the main actions. */
export function EventSummary({ eventId, event, plan, busy, onGenerate, onPrint }: SummaryProps) {
  const perWheelchair = wheelchairSeats(event);
  const wheelchairUsers = event.guests.filter((g) => g.uses_wheelchair).length;
  const seats = event.tables.reduce((sum, t) => sum + t.capacity, 0);
  const needed = event.guests.length + (perWheelchair - 1) * wheelchairUsers;
  const stats: { label: string; value: number; note?: string }[] = [
    { label: 'Guests', value: event.guests.length },
    { label: 'Tables', value: event.tables.length },
    { label: 'Elderly guests', value: event.guests.filter((g) => g.is_elder).length, note: '70 or older' },
    { label: 'Wheelchair users', value: wheelchairUsers, note: `${perWheelchair} seats each` },
    { label: 'Seat-equivalents', value: seats, note: `${needed} needed` },
  ];
  return (
    <section className="summary" aria-labelledby="summary-title">
      <div className="summary-head">
        <h2 id="summary-title">
          Event <span className="event-id">{eventId}</span>
        </h2>
        <p className="muted">{plan ? `Showing plan version ${plan.version}.` : `${plural(event.guests.length, 'guest')} waiting for a seat.`}</p>
      </div>
      <ul className="event-stats" aria-label="The event in numbers">
        {stats.map((s) => (
          <li key={s.label} className="event-stat">
            <span className="event-stat-value">{s.value}</span>
            <span className="event-stat-label">{s.label}</span>
            {s.note && <span className="event-stat-note">{s.note}</span>}
          </li>
        ))}
      </ul>
      <div className="actions">
        <button type="button" className="primary large" onClick={onGenerate} disabled={busy}>
          Generate seating plan
        </button>
        <button type="button" className="secondary" onClick={onPrint} disabled={!plan}>
          <Icon name="printer" /> Print seating chart
        </button>
        <p className="actions-note">
          {plan
            ? 'Generating again makes a new plan version from scratch.'
            : 'Seats every guest: elders warm, wheelchairs at accessible tables, families together.'}
        </p>
      </div>
    </section>
  );
}
