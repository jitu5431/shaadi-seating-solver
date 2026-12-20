// A late RSVP, before and after: what the repair changed, computed from the previous
// plan's seating and the current one. Nothing here is fixed in advance: every number
// and sentence comes from the two plans and the event.
import { plural, ruleChecks } from './plan';
import type { EventData, FullDiff, Plan } from './types';

export type Seating = Record<string, string>;

/** At most this many moved guests reads as "only N": the backend's own limit for keeping a
 * late family together (KEEP_TOGETHER_MAX_MOVES in backend/src/shaadi/config.py). */
export const FEW_MOVES = 6;

/** What changed between two seatings, by the same rules as the backend's compare_plans:
 * guests added (only after), moved (another table) and removed (only before). */
export function comparePlans(before: Seating, after: Seating): FullDiff {
  const added = Object.entries(after)
    .filter(([guest]) => !Object.hasOwn(before, guest))
    .map(([guest, table]) => ({ guest, table }));
  const moved = Object.entries(before)
    .filter(([guest, table]) => Object.hasOwn(after, guest) && after[guest] !== table)
    .map(([guest, table]) => ({ guest, from_table: table, to_table: after[guest] }));
  const removed = Object.entries(before)
    .filter(([guest]) => !Object.hasOwn(after, guest))
    .map(([guest, table]) => ({ guest, table }));
  return { added, moved, removed, moved_count: moved.length };
}

/** The seating before a change, rebuilt from the seating after it and the change
 * (GET /events/{id}/diff), for when the previous plan is not at hand. */
export function previousSeating(after: Seating, diff: FullDiff): Seating {
  const before: Seating = { ...after };
  for (const add of diff.added) delete before[add.guest];
  for (const move of diff.moved) before[move.guest] = move.from_table;
  for (const remove of diff.removed) before[remove.guest] = remove.table;
  return before;
}

export interface MovedGuest {
  guest: string;
  name: string;
  from: string;
  to: string;
  elder: boolean;
  wheelchair: boolean;
}

export interface TableChange {
  movedOut: number;
  movedIn: number;
  added: number;
}

export interface RsvpComparison {
  partyName: string | null;
  partyId: string | null;
  previousVersion: number;
  currentVersion: number;
  previous: Seating;
  /** Guests seated in the previous plan. */
  originalGuests: number;
  /** Guests seated in the current plan. */
  updatedGuests: number;
  added: { guest: string; name: string; table: string }[];
  moved: MovedGuest[];
  /** Previously seated guests who are no longer in the plan (cancelled). */
  removed: number;
  /** Previously seated guests still attending. */
  stillAttending: number;
  /** Of those, the ones at the same table. */
  unchanged: number;
  /** unchanged / stillAttending x 100, or null when nobody was seated before. */
  preservedPct: number | null;
  eldersMoved: number;
  wheelchairUsersMoved: number;
  /** Moved guests who are elders or wheelchair users, each counted once. */
  protectedMoved: number;
  /** As the backend reports it. */
  hardViolations: number;
  /** The page's own check of the hard rules on the current plan. */
  rulesHold: boolean;
  /** The late party's tables, with how many of its guests sit at each. */
  partyTables: { table: string; guests: number }[];
  /** 0: one table; 1: two close tables; 2: otherwise (the backend's together_rank). */
  togetherRank: number | null;
  stage: string;
  /** Tables the repair touched: guests moved out or in, or new guests seated. */
  tables: Map<string, TableChange>;
}

export function buildComparison(event: EventData, plan: Plan, previous: Seating): RsvpComparison {
  const guests = new Map(event.guests.map((g) => [g.id, g]));
  const diff = comparePlans(previous, plan.assignments);
  const moved: MovedGuest[] = diff.moved.map((m) => {
    const guest = guests.get(m.guest);
    return {
      guest: m.guest,
      name: guest?.name ?? m.guest,
      from: m.from_table,
      to: m.to_table,
      elder: guest?.is_elder ?? false,
      wheelchair: guest?.uses_wheelchair ?? false,
    };
  });
  const added = diff.added.map((a) => ({ guest: a.guest, name: guests.get(a.guest)?.name ?? a.guest, table: a.table }));
  const originalGuests = Object.keys(previous).length;
  const stillAttending = originalGuests - diff.removed.length;
  const unchanged = stillAttending - moved.length;

  const tables = new Map<string, TableChange>();
  const change = (table: string) => {
    if (!tables.has(table)) tables.set(table, { movedOut: 0, movedIn: 0, added: 0 });
    return tables.get(table)!;
  };
  for (const m of moved) {
    change(m.from).movedOut += 1;
    change(m.to).movedIn += 1;
  }
  for (const a of added) change(a.table).added += 1;

  const partyIds = new Set(plan.party?.guestIds ?? added.map((a) => a.guest));
  const perTable = new Map<string, number>();
  for (const [guest, table] of Object.entries(plan.assignments)) {
    if (partyIds.has(guest)) perTable.set(table, (perTable.get(table) ?? 0) + 1);
  }
  const rank = plan.metrics.together_rank;

  return {
    partyName: plan.party?.name ?? null,
    partyId: plan.party?.partyId ?? null,
    previousVersion: plan.parentVersion ?? plan.version - 1,
    currentVersion: plan.version,
    previous,
    originalGuests,
    updatedGuests: Object.keys(plan.assignments).length,
    added,
    moved,
    removed: diff.removed.length,
    stillAttending,
    unchanged,
    preservedPct: stillAttending > 0 ? (unchanged / stillAttending) * 100 : null,
    eldersMoved: moved.filter((m) => m.elder).length,
    wheelchairUsersMoved: moved.filter((m) => m.wheelchair).length,
    protectedMoved: moved.filter((m) => m.elder || m.wheelchair).length,
    hardViolations: plan.metrics.hard_violations,
    rulesHold: ruleChecks(event, plan.assignments).every((c) => c.ok),
    partyTables: [...perTable].map(([table, count]) => ({ table, guests: count })).sort((a, b) => a.table.localeCompare(b.table)),
    togetherRank: typeof rank === 'number' ? rank : null,
    stage: plan.stage,
    tables,
  };
}

/** part / whole as a percentage with up to 2 decimals, rounded down, so that it shows
 * 100% only when nobody moved: 397 of 400 is "99.25%". */
export function formatShare(part: number, whole: number): string {
  if (whole <= 0) return 'n/a';
  if (part >= whole) return '100%';
  const hundredths = Math.floor((part * 10000) / whole);
  return `${Number((hundredths / 100).toFixed(2))}%`;
}

export interface Statement {
  tone: 'good' | 'info' | 'bad';
  text: string;
}

export interface Summary {
  headline: string;
  statements: Statement[];
  placement: string;
}

/** The sentences the comparison panel shows, from the actual result. */
export function summarize(c: RsvpComparison): Summary {
  const newGuests = plural(c.added.length, 'new guest');
  const headline =
    c.stillAttending > 0
      ? `${newGuests} accommodated while ${formatShare(c.unchanged, c.stillAttending)} of existing guests kept their original tables.`
      : `${newGuests} accommodated. No guests were seated before.`;

  const statements: Statement[] = [];
  const movedCount = c.moved.length;
  if (movedCount === 0) statements.push({ tone: 'good', text: 'No existing guest had to move.' });
  else if (movedCount <= FEW_MOVES) statements.push({ tone: 'good', text: `Only ${plural(movedCount, 'existing guest')} moved.` });
  else statements.push({ tone: 'info', text: `${plural(movedCount, 'existing guest')} moved.` });

  if (c.protectedMoved === 0) {
    statements.push({ tone: 'good', text: 'No elderly or wheelchair-using guest moved.' });
  } else {
    statements.push({
      tone: 'bad',
      text:
        `${plural(c.protectedMoved, 'elderly or wheelchair-using guest')} had to move ` +
        `(${plural(c.eldersMoved, 'elder')}, ${plural(c.wheelchairUsersMoved, 'wheelchair user')}).`,
    });
  }

  if (c.hardViolations === 0 && c.rulesHold) {
    statements.push({ tone: 'good', text: 'All hard constraints satisfied.' });
  } else if (c.hardViolations > 0) {
    statements.push({ tone: 'bad', text: `${plural(c.hardViolations, 'hard constraint violation')} after the repair.` });
  } else {
    statements.push({ tone: 'bad', text: 'The server reports no hard violations, but this page found a broken rule: see the rule badges.' });
  }

  const party = c.partyName ?? 'The late party';
  let placement: string;
  if (c.partyTables.length === 0) {
    placement = `${party} is not in the current plan.`;
  } else if (c.partyTables.length === 1) {
    const [only] = c.partyTables;
    placement = `${party}: ${only.guests === 1 ? 'the guest sits' : `all ${only.guests} guests sit together`} at ${only.table}.`;
  } else {
    const parts = c.partyTables.map((t) => `${t.table} (${plural(t.guests, 'guest')})`);
    const list = `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
    placement = `${party} is split across ${c.partyTables.length} tables: ${list}.`;
    if (c.togetherRank === 1) placement += ' The tables are next to each other.';
  }
  return { headline, statements, placement };
}
