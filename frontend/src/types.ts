// The API's shapes, as docs/api.md documents them. Fields the API adds are camelCase;
// the solver's own structures (guests, tables, rules, metrics, diff) keep snake_case.

export type Zone = 'warm' | 'normal' | 'draughty';

export interface Guest {
  id: string;
  name: string;
  party_id: string;
  age: number;
  is_elder: boolean;
  uses_wheelchair: boolean;
}

export interface Table {
  id: string;
  capacity: number;
  zone: Zone;
  accessible: boolean;
  x: number;
  y: number;
}

export interface Rule {
  type: string;
  guest_ids: string[];
}

export interface EventCounts {
  guests: number;
  parties: number;
  tables: number;
  rules: number;
  seatsNeeded: number;
  seats: number;
}

export interface EventData {
  eventId: string;
  counts: EventCounts;
  guests: Guest[];
  tables: Table[];
  rules: Rule[];
}

export interface SeedResult {
  eventId: string;
  seeded: boolean;
  counts: EventCounts;
  replacedItems: number;
}

/** POST /sessions: a visitor's own copy of the sample, which expires at expiresAt. */
export interface SessionResult {
  eventId: string;
  seeded: boolean;
  counts: EventCounts;
  expiresAt: string;
}

/** open: any event can be seeded and changed (local runs). sessions: the public demo, where
 * each visitor works on an own copy and only the organiser can seed. */
export type Access = 'open' | 'sessions';

export type ExecutionStatus = 'RUNNING' | 'SUCCEEDED' | 'FAILED';

export interface AttemptSummary {
  attempt: number;
  seed: number;
  status: string;
  score: number | null;
  reasons: string[];
  metrics: Record<string, unknown>;
  stage?: string;
}

export interface LateParty {
  name: string;
  partyId: string;
  guestIds: string[];
}

export interface ExecutionResult {
  version: number;
  score: number;
  bestAttempt: number;
  attempts: AttemptSummary[];
  parentVersion?: number;
  movedCount?: number;
  protectedMoved?: number;
  stage?: string;
  party?: LateParty;
}

export interface Execution {
  executionId: string;
  eventId: string;
  kind: 'solve' | 'rsvp';
  status: ExecutionStatus;
  startedAt: string;
  finishedAt: string | null;
  input: Record<string, unknown>;
  result: ExecutionResult | null;
  error: string | null;
}

export interface Move {
  guest: string;
  from_table: string;
  to_table: string;
}

export interface Diff {
  added: { guest: string; table: string }[];
  moved: Move[];
  moved_count: number;
}

/** GET /events/{eventId}/diff: also lists the guests in "from" but not in "to". */
export interface FullDiff extends Diff {
  removed: { guest: string; table: string }[];
}

export interface DiffResponse {
  eventId: string;
  from: number;
  to: number;
  diff: FullDiff;
}

export interface Health {
  status: string;
  service: string;
  store: string;
  /** "local" (worker processes on the API's machine) or "aws" (Step Functions). */
  workflow: string;
  /** Which access rules apply; older servers do not say (then: open). */
  access?: Access;
  time: string;
}

export interface PlanMetrics {
  hard_violations: number;
  guests_seated: number;
  guests_total: number;
  seat_equivalents_used: number;
  seats_total: number;
  elders_total: number;
  elders_at_warm: number;
  elders_at_normal: number;
  elders_at_draughty: number;
  wheelchair_total: number;
  wheelchair_at_accessible: number;
  apart_rules_total: number;
  apart_rules_satisfied: number;
  parties_total: number;
  parties_kept_together: number;
  parties_kept_together_pct: number;
  families_split: number;
  score: number;
  moved_count?: number;
  protected_moved?: number;
  new_party_tables?: string[];
  [key: string]: unknown;
}

export interface Plan {
  eventId: string;
  version: number;
  kind: 'solve' | 'rsvp';
  createdAt: string;
  executionId: string;
  parentVersion: number | null;
  stage: string;
  attempt: number;
  party: LateParty | null;
  diff: Diff | null;
  status: string;
  score: number;
  metrics: PlanMetrics;
  reasons: string[];
  assignments: Record<string, string>;
}

export interface SolveRequest {
  attempts?: number;
  seconds?: number;
  seed?: number;
}

export interface RsvpRequest {
  party: string;
  size: number;
  ages?: number[];
  wheelchair?: number;
  attempts?: number;
  seconds?: number;
  seed?: number;
}
