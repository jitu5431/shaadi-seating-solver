// What the views derive from an event and a plan: where everyone sits, table loads,
// party colours, the hard-rule checks, the attempt statistics and a late RSVP's changes.
import type { AttemptSummary, EventData, Guest, Move, Plan, Table } from './types';

/** The backend's default: WHEELCHAIR_SEATS in backend/src/shaadi/models.py. */
const DEFAULT_WHEELCHAIR_SEATS = 2;

/** Seat-equivalents per wheelchair user. The API's counts say it: every guest needs one
 * seat, and each wheelchair user needs the extra (seatsNeeded - guests) / users. If the
 * counts do not describe this guest list, the backend's default. */
export function wheelchairSeats(event: EventData): number {
  const users = event.guests.filter((g) => g.uses_wheelchair).length;
  const extra = event.counts.seatsNeeded - event.counts.guests;
  if (users === 0 || event.counts.guests !== event.guests.length || extra < 0 || extra % users !== 0) {
    return DEFAULT_WHEELCHAIR_SEATS;
  }
  return 1 + extra / users;
}

export interface Hall {
  /** Whether the tables sit on a grid small enough to draw as the hall's layout. */
  positioned: boolean;
  cols: number;
  rows: number;
  place: Map<string, { col: number; row: number }>;
  /** Tables from the front row to the back, left to right. */
  order: Table[];
}

const MAX_GRID = 12;

/** The hall as a grid: each distinct x is a column and each distinct y a row, from the front. */
export function hallLayout(tables: Table[]): Hall {
  const xs = [...new Set(tables.map((t) => t.x))].sort((a, b) => a - b);
  const ys = [...new Set(tables.map((t) => t.y))].sort((a, b) => a - b);
  const place = new Map(tables.map((t) => [t.id, { col: xs.indexOf(t.x) + 1, row: ys.indexOf(t.y) + 1 }]));
  const order = [...tables].sort((a, b) => a.y - b.y || a.x - b.x || a.id.localeCompare(b.id));
  return { positioned: xs.length <= MAX_GRID && ys.length <= MAX_GRID, cols: xs.length, rows: ys.length, place, order };
}

/** Table id -> the guests seated there, each party together, parties in the event's order. */
export function seating(event: EventData, plan: Plan | null): Map<string, Guest[]> {
  const byTable = new Map<string, Guest[]>(event.tables.map((t) => [t.id, []]));
  if (!plan) return byTable;
  const partyOrder = new Map<string, number>();
  for (const guest of event.guests) {
    if (!partyOrder.has(guest.party_id)) partyOrder.set(guest.party_id, partyOrder.size);
  }
  for (const guest of event.guests) {
    byTable.get(plan.assignments[guest.id])?.push(guest);
  }
  for (const guests of byTable.values()) {
    guests.sort((a, b) => (partyOrder.get(a.party_id) ?? 0) - (partyOrder.get(b.party_id) ?? 0));
  }
  return byTable;
}

/** Seat-equivalents taken by these guests. */
export function seatsTaken(guests: Guest[], perWheelchair: number): number {
  return guests.reduce((total, guest) => total + (guest.uses_wheelchair ? perWheelchair : 1), 0);
}

// ---- party colours ----

/** Eight categorical colours (a colour-blind-checked chart palette), in a fixed order. */
export const PARTY_COLORS = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647'];

/** Pairs of PARTY_COLORS (by index) that are hard to tell apart side by side, with normal
 * or colour-blind vision (OKLab distance under 15, or under 6 for colour-blind vision). */
const SIMILAR: ReadonlyArray<readonly [number, number]> = [
  [0, 6], // blue, violet
  [1, 3], // orange, yellow
  [1, 4], // orange, magenta
  [1, 5], // orange, green
  [1, 7], // orange, red
  [2, 4], // aqua, magenta
  [4, 7], // magenta, red
];

export function similarColors(a: number, b: number): boolean {
  return SIMILAR.some(([x, y]) => (x === a && y === b) || (x === b && y === a));
}

function hash(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

/** A colour for each party. 110 parties share 8 colours, so each party keeps a colour
 * chosen from its id, unless that would put it beside a party with the same colour, or
 * one that is hard to tell apart, at one of its tables: then it takes the next colour that
 * does not. A party's colour therefore changes only when its neighbours change. */
export function partyColors(event: EventData, plan: Plan | null): Map<string, string> {
  const parties = [...new Set(event.guests.map((g) => g.party_id))].sort();
  const tablesOf = new Map<string, Set<string>>();
  const partiesAt = new Map<string, Set<string>>();
  for (const guest of event.guests) {
    const table = plan?.assignments[guest.id];
    if (!table) continue;
    if (!tablesOf.has(guest.party_id)) tablesOf.set(guest.party_id, new Set());
    tablesOf.get(guest.party_id)!.add(table);
    if (!partiesAt.has(table)) partiesAt.set(table, new Set());
    partiesAt.get(table)!.add(guest.party_id);
  }
  const slot = new Map<string, number>();
  for (const party of parties) {
    const neighbours: number[] = [];
    for (const table of tablesOf.get(party) ?? []) {
      for (const other of partiesAt.get(table) ?? []) {
        const taken = slot.get(other);
        if (other !== party && taken !== undefined) neighbours.push(taken);
      }
    }
    const preferred = hash(party) % PARTY_COLORS.length;
    let best = preferred;
    let bestCost = Infinity;
    for (let step = 0; step < PARTY_COLORS.length; step++) {
      const candidate = (preferred + step) % PARTY_COLORS.length;
      const cost = neighbours.reduce((sum, n) => sum + (n === candidate ? 100 : similarColors(n, candidate) ? 1 : 0), 0);
      if (cost < bestCost) {
        best = candidate;
        bestCost = cost;
      }
    }
    slot.set(party, best);
  }
  return new Map(parties.map((p) => [p, PARTY_COLORS[slot.get(p) ?? 0]]));
}

// ---- names ----

const TITLES = new Set(['Uncle', 'Aunty', 'Auntie', 'Nani', 'Nana', 'Dadi', 'Dada', 'Dr.', 'Mr.', 'Mrs.', 'Ms.']);

/** The name on a guest chip: the first name ("Lata Das" -> "Lata"), keeping a title
 * ("Uncle Rakesh") and a late guest's number ("Sharma family #2" -> "Sharma #2"). */
export function shortName(name: string): string {
  const words = name.trim().split(/\s+/);
  const late = /#(\d+)$/.exec(name);
  if (late && words.length > 1) return `${words[0]} #${late[1]}`;
  if (words.length > 1 && TITLES.has(words[0])) return `${words[0]} ${words[1]}`;
  return words[0] || name;
}

// ---- the hard rules ----

export interface RuleCheck {
  id: string;
  label: string;
  ok: boolean;
  detail: string;
}

/** The hard rules, checked on the plan in the browser: everyone seated, no table over
 * capacity, wheelchair users at accessible tables, no elder in the draught, and each
 * apart rule. The server checks every plan before saving it; this shows the result. */
export function ruleChecks(event: EventData, plan: Plan): RuleCheck[] {
  const perWheelchair = wheelchairSeats(event);
  const guests = new Map(event.guests.map((g) => [g.id, g]));
  const tables = new Map(event.tables.map((t) => [t.id, t]));
  const loads = new Map<string, number>();
  let seated = 0;
  let wheelchairUsers = 0;
  let wheelchairOk = 0;
  let elders = 0;
  let eldersInDraught = 0;
  for (const guest of event.guests) {
    const table = tables.get(plan.assignments[guest.id]);
    if (guest.uses_wheelchair) wheelchairUsers += 1;
    if (guest.is_elder) elders += 1;
    if (!table) continue;
    seated += 1;
    loads.set(table.id, (loads.get(table.id) ?? 0) + (guest.uses_wheelchair ? perWheelchair : 1));
    if (guest.uses_wheelchair && table.accessible) wheelchairOk += 1;
    if (guest.is_elder && table.zone === 'draughty') eldersInDraught += 1;
  }
  const over = event.tables.filter((t) => (loads.get(t.id) ?? 0) > t.capacity).map((t) => t.id);

  const checks: RuleCheck[] = [
    {
      id: 'seated',
      label: 'Everyone seated',
      ok: seated === event.guests.length,
      detail: `${seated} of ${event.guests.length} guests have a table.`,
    },
    {
      id: 'capacity',
      label: 'No table over capacity',
      ok: over.length === 0,
      detail: over.length ? `Over capacity: ${over.join(', ')}.` : 'Every table has room for the guests seated there.',
    },
    {
      id: 'wheelchair',
      label: 'Wheelchair users at accessible tables',
      ok: wheelchairOk === wheelchairUsers,
      detail: `${wheelchairOk} of ${wheelchairUsers} wheelchair users sit at accessible tables.`,
    },
    {
      id: 'draught',
      label: 'No elders in the draught',
      ok: eldersInDraught === 0,
      detail: `${eldersInDraught} of ${elders} elders sit at draughty tables.`,
    },
  ];
  event.rules.forEach((rule, i) => {
    if (rule.type !== 'apart' || rule.guest_ids.length !== 2) return;
    const [idA, idB] = rule.guest_ids;
    const nameA = guests.get(idA)?.name ?? idA;
    const nameB = guests.get(idB)?.name ?? idB;
    const tableA = plan.assignments[idA];
    const tableB = plan.assignments[idB];
    const uncles = nameA.startsWith('Uncle ') && nameB.startsWith('Uncle ');
    checks.push({
      id: `apart-${i}`,
      label: uncles ? 'Uncles apart' : `${nameA} and ${nameB} apart`,
      ok: tableA !== undefined && tableB !== undefined && tableA !== tableB,
      detail: `${nameA} sits at ${tableA ?? 'no table'} and ${nameB} at ${tableB ?? 'no table'}.`,
    });
  });
  return checks;
}

// ---- attempts ----

export interface AttemptStats {
  count: number;
  failed: number;
  best: number | null;
  median: number | null;
  worst: number | null;
}

/** Best, median and worst total penalty over the attempts that found a valid plan. */
export function attemptStats(attempts: AttemptSummary[]): AttemptStats {
  const scores = attempts
    .map((a) => a.score)
    .filter((s): s is number => typeof s === 'number')
    .sort((a, b) => a - b);
  const n = scores.length;
  const median = n === 0 ? null : n % 2 === 1 ? scores[(n - 1) / 2] : (scores[n / 2 - 1] + scores[n / 2]) / 2;
  return {
    count: attempts.length,
    failed: attempts.length - n,
    best: n ? scores[0] : null,
    median,
    worst: n ? scores[n - 1] : null,
  };
}

// ---- a late RSVP's changes ----

export interface NamedMove extends Move {
  name: string;
}

export interface LateChange {
  partyName: string | null;
  tables: string[];
  added: number;
  moved: NamedMove[];
  movedCount: number;
  protectedMoved: number;
  stage: string;
}

/** What a late RSVP changed, with guest names; null for a plan from a solve. */
export function lateChange(event: EventData, plan: Plan): LateChange | null {
  if (plan.kind !== 'rsvp' || !plan.diff) return null;
  const names = new Map(event.guests.map((g) => [g.id, g.name]));
  const tables = Array.isArray(plan.metrics.new_party_tables)
    ? plan.metrics.new_party_tables
    : [...new Set(plan.diff.added.map((a) => a.table))].sort();
  return {
    partyName: plan.party?.name ?? null,
    tables,
    added: plan.diff.added.length,
    moved: plan.diff.moved.map((m) => ({ ...m, name: names.get(m.guest) ?? m.guest })),
    movedCount: plan.diff.moved_count,
    protectedMoved: typeof plan.metrics.protected_moved === 'number' ? plan.metrics.protected_moved : 0,
    stage: plan.stage,
  };
}

// ---- wording ----

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

export function formatScore(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

export function formatPercent(value: number): string {
  return `${Number.isInteger(value) ? value : value.toFixed(1)}%`;
}

export function joinTables(tables: string[]): string {
  if (tables.length <= 1) return tables.join('');
  return `${tables.slice(0, -1).join(', ')} and ${tables[tables.length - 1]}`;
}
