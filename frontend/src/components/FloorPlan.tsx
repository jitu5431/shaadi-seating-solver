import { useMemo, type CSSProperties } from 'react';
import {
  hallLayout,
  partyColors,
  plural,
  ruleChecks,
  seating,
  seatsTaken,
  shortName,
  wheelchairSeats,
} from '../plan';
import type { EventData, Guest, Move, Plan, Table, Zone } from '../types';
import { RuleBadges } from './RuleBadges';

const ZONE_LABEL: Record<Zone, string> = { warm: 'Warm', normal: 'Normal', draughty: 'Draughty' };
const ZONE_ICON: Record<Zone, string> = { warm: '☀', normal: '', draughty: '❄' };

function vars(values: Record<string, string | number>): CSSProperties {
  return values as CSSProperties;
}

interface Props {
  event: EventData;
  plan: Plan | null;
}

/** The hall from the stage to the entrance: one card per table, coloured by zone, with a
 * chip per guest. Guests a late RSVP moved, and the late guests, are highlighted. */
export function FloorPlan({ event, plan }: Props) {
  const hall = useMemo(() => hallLayout(event.tables), [event.tables]);
  const byTable = useMemo(() => seating(event, plan), [event, plan]);
  const colors = useMemo(() => partyColors(event, plan), [event, plan]);
  const checks = useMemo(() => (plan ? ruleChecks(event, plan) : null), [event, plan]);
  const perWheelchair = wheelchairSeats(event);
  const moved = useMemo(() => new Map((plan?.diff?.moved ?? []).map((m) => [m.guest, m])), [plan]);
  const added = useMemo(() => new Set((plan?.diff?.added ?? []).map((a) => a.guest)), [plan]);

  return (
    <section className="floor" aria-labelledby="floor-title">
      <div className="floor-head">
        <h2 id="floor-title" tabIndex={-1}>
          Floor plan
        </h2>
        {checks ? (
          <RuleBadges checks={checks} />
        ) : (
          <p className="muted">No plan yet: the tables are empty. Press Generate seating plan to seat everyone.</p>
        )}
      </div>
      <Legend perWheelchair={perWheelchair} />
      <div className="hall-frame">
        <p className="hall-label" aria-hidden="true">
          Stage
        </p>
        <ol
          className={hall.positioned ? 'hall positioned' : 'hall'}
          style={vars({ '--cols': hall.cols })}
          aria-label="Tables, from the stage to the main entrance"
        >
          {hall.order.map((table) => (
            <TableCard
              key={table.id}
              table={table}
              place={hall.place.get(table.id) ?? { col: 1, row: 1 }}
              guests={byTable.get(table.id) ?? []}
              colors={colors}
              perWheelchair={perWheelchair}
              moved={moved}
              added={added}
            />
          ))}
        </ol>
        <p className="hall-label" aria-hidden="true">
          Main entrance
        </p>
      </div>
    </section>
  );
}

interface TableCardProps {
  table: Table;
  place: { col: number; row: number };
  guests: Guest[];
  colors: Map<string, string>;
  perWheelchair: number;
  moved: Map<string, Move>;
  added: Set<string>;
}

export function TableCard({ table, place, guests, colors, perWheelchair, moved, added }: TableCardProps) {
  const load = seatsTaken(guests, perWheelchair);
  const changed = guests.some((g) => moved.has(g.id) || added.has(g.id));
  return (
    <li
      className="table-card"
      data-table={table.id}
      data-zone={table.zone}
      data-accessible={table.accessible}
      data-changed={changed || undefined}
      style={vars({ '--col': place.col, '--row': place.row })}
    >
      <div className="table-head">
        <h3 className="table-id">{table.id}</h3>
        <span className="zone-tag">
          {ZONE_ICON[table.zone] && <span aria-hidden="true">{ZONE_ICON[table.zone]} </span>}
          {ZONE_LABEL[table.zone]}
        </span>
        {table.accessible && (
          <span className="access-tag" title="Accessible table: step-free, with room for a wheelchair">
            <span aria-hidden="true">♿</span>
            <span className="sr-only">Accessible</span>
          </span>
        )}
        <span className="table-load" title={`Seat-equivalents taken: a wheelchair user takes ${perWheelchair}`}>
          {load}/{table.capacity}
          <span className="sr-only"> seats taken, {plural(guests.length, 'guest')}</span>
        </span>
      </div>
      {guests.length > 0 ? (
        <ul className="chips" aria-label={`Guests at ${table.id}`}>
          {guests.map((guest) => (
            <GuestChip
              key={guest.id}
              guest={guest}
              color={colors.get(guest.party_id) ?? '#8a8a8a'}
              move={moved.get(guest.id)}
              isNew={added.has(guest.id)}
            />
          ))}
        </ul>
      ) : (
        <p className="table-empty">Empty</p>
      )}
    </li>
  );
}

interface GuestChipProps {
  guest: Guest;
  color: string;
  move?: Move;
  isNew: boolean;
}

export function GuestChip({ guest, color, move, isNew }: GuestChipProps) {
  const description = [
    guest.name,
    `age ${guest.age}`,
    guest.is_elder ? 'elder' : null,
    guest.uses_wheelchair ? 'wheelchair user' : null,
    `party ${guest.party_id}`,
    move ? `moved from ${move.from_table} to ${move.to_table}` : null,
    isNew ? 'late RSVP' : null,
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <li
      className="chip"
      data-guest={guest.id}
      data-party={guest.party_id}
      data-elder={guest.is_elder}
      data-wheelchair={guest.uses_wheelchair}
      data-moved={move ? 'true' : undefined}
      data-new={isNew ? 'true' : undefined}
      style={vars({ '--party': color })}
      title={description}
    >
      <span className="chip-visual" aria-hidden="true">
        {move && <span className="chip-mark">↪</span>}
        {isNew && <span className="chip-mark">+</span>}
        <span className="chip-name">{shortName(guest.name)}</span>
        {guest.is_elder && <span className="chip-icon">🧓</span>}
        {guest.uses_wheelchair && <span className="chip-icon">♿</span>}
      </span>
      <span className="sr-only">{description}</span>
    </li>
  );
}

function Legend({ perWheelchair }: { perWheelchair: number }) {
  return (
    <ul className="legend" aria-label="Legend">
      <li>
        <span className="legend-swatch" data-zone="warm" aria-hidden="true" /> Warm table
      </li>
      <li>
        <span className="legend-swatch" data-zone="normal" aria-hidden="true" /> Normal table
      </li>
      <li>
        <span className="legend-swatch" data-zone="draughty" aria-hidden="true" /> Draughty table: no elders
      </li>
      <li>
        <span aria-hidden="true">♿</span> Accessible table, or a wheelchair user (takes {perWheelchair} seats)
      </li>
      <li>
        <span aria-hidden="true">🧓</span> Elder, 70 or older
      </li>
      <li>
        <span className="legend-chip" aria-hidden="true" /> Chip colour: the guest's party
      </li>
      <li>
        <span className="legend-chip legend-moved" aria-hidden="true">
          ↪
        </span>{' '}
        Moved by the late RSVP
      </li>
      <li>
        <span className="legend-chip legend-new" aria-hidden="true">
          +
        </span>{' '}
        Late RSVP guest
      </li>
    </ul>
  );
}
