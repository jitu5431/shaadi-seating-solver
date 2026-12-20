import { hallLayout, plural, seating } from '../plan';
import type { EventData, Plan } from '../types';

interface Props {
  eventId: string;
  event: EventData;
  plan: Plan;
}

/** The seating chart for printing (Print seating chart, or the browser's own print): each
 * table with its guests' names and party ids, in hall order. It leaves out what guests
 * would not want on a wall chart: ages, wheelchairs, seating rules and solver details. */
export function PrintChart({ eventId, event, plan }: Props) {
  const byTable = seating(event, plan.assignments);
  const tables = hallLayout(event.tables).order;
  const seated = Object.keys(plan.assignments).length;
  return (
    <section className="print-chart" aria-hidden="true">
      <header className="print-head">
        <h2>Seating chart</h2>
        <p>
          Event {eventId} · plan version {plan.version} · {plural(seated, 'guest')} at {plural(tables.length, 'table')}
        </p>
      </header>
      <div className="print-tables">
        {tables.map((table) => {
          const guests = byTable.get(table.id) ?? [];
          return (
            <article key={table.id} className="print-table">
              <h3>
                {table.id} <span>{plural(guests.length, 'guest')}</span>
              </h3>
              <ol>
                {guests.map((g) => (
                  <li key={g.id}>
                    {g.name} <span className="print-party">{g.party_id}</span>
                  </li>
                ))}
              </ol>
            </article>
          );
        })}
      </div>
    </section>
  );
}
