// The quality benchmark of the original sample event. It applies only to that event (the
// guests and rules the benchmark was computed on) scored with the default weights, so the
// page shows it only when both are checked.
import { canonicalJson, sha256Hex } from './fingerprint';
import { wheelchairSeats } from './plan';
import type { EventData, Plan } from './types';

export const SAMPLE_BENCHMARK = {
  /** SAMPLE_GUESTS_AND_RULES_SHA256 in backend/tests/test_sample_data.py: the seed-2026 sample. */
  guestsAndRulesSha256: '5c44e4759d3500d55dcb7b8e024183bc7ff89fe1cb025b6b9181f58848abab73',
  /** The organiser's independent exact optimisation check of that sample (CLAUDE.md, Step 3). */
  totalPenalty: 104,
};

/** The default scoring weights: DEFAULT_WEIGHTS in backend/src/shaadi/config.py. */
export const DEFAULT_SCORING = {
  elderAge: 70,
  elderNotWarm: 40,
  elderPriorityStepYears: 5,
  partySplit: 60,
  seatImbalance: 2,
};

/** Whether these are the original sample's guests and rules. */
export function isOriginalSample(event: EventData): boolean {
  return sha256Hex(canonicalJson({ guests: event.guests, rules: event.rules })) === SAMPLE_BENCHMARK.guestsAndRulesSha256;
}

/** The three penalty parts of a plan, scored with the default weights. */
export function defaultPenalties(event: EventData, plan: Plan): { warmth: number; split: number; balance: number } {
  const w = DEFAULT_SCORING;
  const zone = new Map(event.tables.map((t) => [t.id, t.zone]));
  let warmth = 0;
  for (const guest of event.guests) {
    if (!guest.is_elder) continue;
    const where = zone.get(plan.assignments[guest.id]);
    const priority = 1 + Math.floor((guest.age - w.elderAge) / w.elderPriorityStepYears);
    if (where === 'normal') warmth += w.elderNotWarm * priority;
    else if (where === 'draughty') return { warmth: NaN, split: NaN, balance: NaN }; // never in a valid plan
  }
  const partyTables = new Map<string, Set<string>>();
  for (const guest of event.guests) {
    const table = plan.assignments[guest.id];
    if (!table) continue;
    if (!partyTables.has(guest.party_id)) partyTables.set(guest.party_id, new Set());
    partyTables.get(guest.party_id)!.add(table);
  }
  let split = 0;
  for (const tables of partyTables.values()) split += w.partySplit * (tables.size - 1);

  const perWheelchair = wheelchairSeats(event);
  const load = new Map(event.tables.map((t) => [t.id, 0]));
  for (const guest of event.guests) {
    const table = plan.assignments[guest.id];
    if (load.has(table)) load.set(table, load.get(table)! + (guest.uses_wheelchair ? perWheelchair : 1));
  }
  const n = event.tables.length;
  const seated = [...load.values()].reduce((a, b) => a + b, 0);
  const q = Math.floor(seated / n);
  const r = seated % n;
  const minimum = (n - r) * q * q + r * (q + 1) * (q + 1);
  const squares = [...load.values()].reduce((sum, l) => sum + l * l, 0);
  return { warmth, split, balance: w.seatImbalance * (squares - minimum) };
}

/** Whether the plan's reported penalties are what the default weights give: then the
 * backend scored it with the default configuration. */
export function scoredWithDefaults(event: EventData, plan: Plan): boolean {
  const m = plan.metrics;
  const p = defaultPenalties(event, plan);
  return m.elder_warmth_penalty === p.warmth && m.party_split_penalty === p.split && m.seat_imbalance_penalty === p.balance;
}
