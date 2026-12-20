// Plain-language explanations of the seating, for the organiser. Every sentence is computed
// from the event, the seating shown, the venue layout or the late RSVP's comparison: a fact
// or a hard rule, never a guess at why the optimiser preferred one choice over another.
import type { RsvpComparison, Seating } from './comparison';
import { plural } from './plan';
import type { EventData, Guest, Table, Zone } from './types';
import type { VenueLayout } from './venues';

export interface Explained {
  title: string;
  lines: string[];
  /** Guests and tables to highlight on the floor plan. */
  guests: Set<string>;
  tables: Set<string>;
}

export interface ExplainContext {
  event: EventData;
  /** The seating shown on the floor plan. */
  seating: Seating;
  perWheelchair: number;
  venue: VenueLayout | null;
  comparison: RsvpComparison | null;
}

const ZONE_NAME: Record<Zone, string> = { warm: 'Warm', normal: 'Normal', draughty: 'Draughty' };

function seatsOf(guest: Guest, perWheelchair: number): number {
  return guest.uses_wheelchair ? perWheelchair : 1;
}

function loads(ctx: ExplainContext, seating: Seating = ctx.seating): Map<string, number> {
  const load = new Map(ctx.event.tables.map((t) => [t.id, 0]));
  for (const guest of ctx.event.guests) {
    const table = seating[guest.id];
    if (table !== undefined && load.has(table)) load.set(table, load.get(table)! + seatsOf(guest, ctx.perWheelchair));
  }
  return load;
}

function list(items: string[]): string {
  if (items.length <= 1) return items.join('');
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`;
}

/** What a table's zone means, with the venue's own description of where it is. */
function zoneLines(table: Table, venue: VenueLayout | null): string[] {
  const where = venue?.zoneNotes?.[table.zone];
  const rule =
    table.zone === 'warm'
      ? 'Warm tables go to elders first.'
      : table.zone === 'draughty'
        ? 'No elder is ever seated here: a hard rule.'
        : null;
  return [[`${ZONE_NAME[table.zone]} zone.`, where, rule].filter(Boolean).join(' ')];
}

function accessLine(table: Table, venue: VenueLayout | null): string | null {
  if (!table.accessible) return null;
  return venue
    ? `This table has step-free access: it is within ${venue.stepFreeReach} m of the step-free route from the ${venue.back.toLowerCase()}.`
    : 'This table is marked accessible: wheelchair users can sit here.';
}

export function explainTable(ctx: ExplainContext, tableId: string): Explained | null {
  const table = ctx.event.tables.find((t) => t.id === tableId);
  if (!table) return null;
  const guests = ctx.event.guests.filter((g) => ctx.seating[g.id] === tableId);
  const load = loads(ctx).get(tableId) ?? 0;
  const wheelchairs = guests.filter((g) => g.uses_wheelchair).length;
  const lines = [...zoneLines(table, ctx.venue)];
  const access = accessLine(table, ctx.venue);
  if (access) lines.push(access);
  lines.push(
    `${load} of ${table.capacity} seat-equivalents taken by ${plural(guests.length, 'guest')}` +
      (wheelchairs > 0 ? ` (a wheelchair user takes ${ctx.perWheelchair}).` : '.'),
  );
  const change = ctx.comparison?.tables.get(tableId);
  if (change) {
    const parts = [
      change.movedOut ? `${plural(change.movedOut, 'guest')} moved out` : null,
      change.movedIn ? `${plural(change.movedIn, 'guest')} moved in` : null,
      change.added ? `${plural(change.added, 'new guest')} seated` : null,
    ].filter((p): p is string => p !== null);
    lines.push(`Late RSVP: ${list(parts)}.`);
  }
  return { title: `Table ${table.id}`, lines, guests: new Set(guests.map((g) => g.id)), tables: new Set([tableId]) };
}

/** Seat-equivalents the elders' families need, and the warm tables' capacity. */
export function warmDemand(event: EventData, perWheelchair: number): { need: number; warmSeats: number } {
  const elderParties = new Set(event.guests.filter((g) => g.is_elder).map((g) => g.party_id));
  const need = event.guests.filter((g) => elderParties.has(g.party_id)).reduce((sum, g) => sum + seatsOf(g, perWheelchair), 0);
  const warmSeats = event.tables.filter((t) => t.zone === 'warm').reduce((sum, t) => sum + t.capacity, 0);
  return { need, warmSeats };
}

export function explainGuest(ctx: ExplainContext, guestId: string): Explained | null {
  const guest = ctx.event.guests.find((g) => g.id === guestId);
  if (!guest) return null;
  const tableId = ctx.seating[guest.id];
  const table = ctx.event.tables.find((t) => t.id === tableId) ?? null;
  const lines: string[] = [];
  const highlightTables = new Set<string>(tableId ? [tableId] : []);
  lines.push(
    table
      ? `Age ${guest.age} · party ${guest.party_id} · table ${table.id}, ${ZONE_NAME[table.zone].toLowerCase()} zone${table.accessible ? ', accessible' : ''}.`
      : `Age ${guest.age} · party ${guest.party_id} · not seated in the plan shown.`,
  );

  if (guest.is_elder && table) {
    if (table.zone === 'warm') lines.push('As an elder, this guest sits at a warm table, away from the draught.');
    else if (table.zone === 'normal') {
      lines.push('As an elder, this guest sits at a normal table: elders never sit at draughty tables.');
      const { need, warmSeats } = warmDemand(ctx.event, ctx.perWheelchair);
      if (need > warmSeats) {
        lines.push(`Not every elder can sit warm: elders' families need ${need} seat-equivalents, and the warm tables hold ${warmSeats}.`);
      }
    }
  }
  if (guest.uses_wheelchair && table) {
    lines.push(
      `Uses a wheelchair: takes ${ctx.perWheelchair} seat-equivalents and sits at an accessible table, a hard rule.` +
        (ctx.venue && table.accessible ? ` ${table.id} is within ${ctx.venue.stepFreeReach} m of the step-free route.` : ''),
    );
  }

  const names = new Map(ctx.event.guests.map((g) => [g.id, g.name]));
  for (const rule of ctx.event.rules) {
    if (rule.type !== 'apart' || !rule.guest_ids.includes(guest.id)) continue;
    for (const other of rule.guest_ids.filter((id) => id !== guest.id)) {
      const otherTable = ctx.seating[other];
      lines.push(
        `Seated apart from ${names.get(other) ?? other}${otherTable ? ` (at ${otherTable})` : ''} because of an explicit seating rule.`,
      );
      if (otherTable) highlightTables.add(otherTable);
    }
  }

  const c = ctx.comparison;
  const move = c?.moved.find((m) => m.guest === guest.id);
  if (c && move) {
    const party = ctx.event.guests.filter((g) => g.party_id === guest.party_id);
    const together = party.length > 1 && party.every((g) => c.moved.some((m) => m.guest === g.id && m.to === move.to));
    lines.push(
      `Moved from ${move.from} to ${move.to} to make room for ${c.partyName ? `the late RSVP “${c.partyName}”` : 'a late RSVP'}` +
        (together ? `, together with their whole party (${plural(party.length, 'guest')}).` : '.'),
    );
    highlightTables.add(move.from);
  } else if (c?.added.some((a) => a.guest === guest.id)) {
    lines.push(`Late RSVP guest, seated by the repair: ${c.stage}.`);
  }

  return { title: guest.name, lines, guests: new Set([guest.id]), tables: highlightTables };
}

/** What a hard-rule badge covers, with the guests and tables it is about. */
export function explainRule(ctx: ExplainContext, ruleId: string): Explained | null {
  const { event, seating } = ctx;
  const seated = event.guests.filter((g) => seating[g.id] !== undefined);
  const zone = new Map(event.tables.map((t) => [t.id, t.zone]));
  const names = new Map(event.guests.map((g) => [g.id, g.name]));

  if (ruleId === 'seated') {
    return {
      title: 'Everyone seated',
      lines: [`${seated.length} of ${event.guests.length} guests have a table.`],
      guests: new Set(),
      tables: new Set(),
    };
  }
  if (ruleId === 'capacity') {
    const load = loads(ctx);
    const full = event.tables.filter((t) => (load.get(t.id) ?? 0) >= t.capacity).map((t) => t.id);
    const over = event.tables.filter((t) => (load.get(t.id) ?? 0) > t.capacity).map((t) => t.id);
    return {
      title: 'No table over capacity',
      lines: [
        over.length
          ? `Over capacity: ${list(over)}.`
          : `Every table is within its capacity in seat-equivalents (a wheelchair user takes ${ctx.perWheelchair}).`,
        full.length ? `Full: ${list(full)}.` : 'No table is full.',
      ],
      guests: new Set(),
      tables: new Set(full),
    };
  }
  if (ruleId === 'wheelchair') {
    const users = seated.filter((g) => g.uses_wheelchair);
    const accessible = event.tables.filter((t) => t.accessible).map((t) => t.id);
    const ok = users.filter((g) => accessible.includes(seating[g.id])).length;
    return {
      title: 'Wheelchair users at accessible tables',
      lines: [
        `${ok} of ${plural(users.length, 'wheelchair user')} sit at accessible tables: ${list(accessible)}.`,
        ctx.venue ? ctx.venue.stepFreeRouteDescription : 'Accessible tables are marked with the wheelchair symbol.',
      ],
      guests: new Set(users.map((g) => g.id)),
      tables: new Set(accessible),
    };
  }
  if (ruleId === 'draught') {
    const elders = seated.filter((g) => g.is_elder);
    const at = (z: Zone) => elders.filter((g) => zone.get(seating[g.id]) === z).length;
    return {
      title: 'No elders in the draught',
      lines: [
        `${plural(elders.length, 'elder')} (70 or older): ${at('warm')} at warm tables, ${at('normal')} at normal tables, ${at('draughty')} at draughty tables.`,
      ],
      guests: new Set(elders.map((g) => g.id)),
      tables: new Set(event.tables.filter((t) => t.zone === 'draughty').map((t) => t.id)),
    };
  }
  const apart = /^apart-(\d+)$/.exec(ruleId);
  if (apart) {
    const rule = event.rules[Number(apart[1])];
    if (!rule) return null;
    const people = rule.guest_ids.map((id) => `${names.get(id) ?? id} (${seating[id] ?? 'no table'})`);
    const tables = rule.guest_ids.map((id) => seating[id]).filter((t): t is string => t !== undefined);
    const separate = new Set(tables).size === rule.guest_ids.length;
    return {
      title: rule.guest_ids.map((id) => names.get(id) ?? id).join(' and '),
      lines: [
        separate
          ? `${list(people)} sit at different tables because of an explicit seating rule.`
          : `${list(people)} should sit apart, but share a table.`,
      ],
      guests: new Set(rule.guest_ids),
      tables: new Set(tables),
    };
  }
  return null;
}

/** Why a late family could not simply sit down: only what the plan before it shows. */
export function rsvpReasons(event: EventData, comparison: RsvpComparison, perWheelchair: number): string[] {
  if (comparison.moved.length === 0 && comparison.partyTables.length <= 1) return [];
  const newIds = new Set(comparison.added.map((a) => a.guest));
  const party = event.guests.filter((g) => newIds.has(g.id));
  if (party.length === 0) return [];
  const need = party.reduce((sum, g) => sum + seatsOf(g, perWheelchair), 0);
  const ctx: ExplainContext = { event, seating: comparison.previous, perWheelchair, venue: null, comparison: null };
  const load = loads(ctx, comparison.previous);
  const free = (t: Table) => t.capacity - (load.get(t.id) ?? 0);
  const wheelchair = party.some((g) => g.uses_wheelchair);
  const elder = party.some((g) => g.is_elder);
  const eligible = event.tables.filter((t) => (!wheelchair || t.accessible) && (!elder || t.zone !== 'draughty'));
  if (eligible.length === 0) return [];
  const roomiest = eligible.reduce((best, t) => (free(t) > free(best) ? t : best));
  if (free(roomiest) >= need) return [];
  const kind = wheelchair ? 'accessible table' : elder ? 'table outside the draught' : 'table';
  return [
    `The family needs ${need} seat-equivalents` +
      (wheelchair ? `, with a wheelchair user at an accessible table` : '') +
      `. Before the RSVP, no ${kind} had that much room: the most free was ${free(roomiest)} at ${roomiest.id}.`,
  ];
}
