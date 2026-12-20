// The request and response examples in docs/api.md, the API's documented contract. The
// backend's test_api_docs.py checks them against the real handlers, so mocking the API
// with them keeps the frontend's tests in step with the backend.
//
// Each example is a marker followed by a fenced block:
//   <!-- example: NAME request [setup=...] -->   ```http  METHOD PATH [headers] [body] ```
//   <!-- example: NAME response STATUS -->      ```json  BODY ```
import apiDoc from '../../../docs/api.md?raw';
import type { EventData, Execution, Guest, Plan, Table } from '../types';

export interface ExampleRequest {
  method: string;
  path: string;
  body: unknown;
}

export interface Example {
  name: string;
  request?: ExampleRequest;
  status?: number;
  response?: unknown;
}

function parse(markdown: string): Map<string, Example> {
  const examples = new Map<string, Example>();
  const pattern = /<!-- example: (\S+) (request|response)(?: (\d{3}))?[^>]*-->\s*```(\w+)\n([\s\S]*?)```/g;
  for (const match of markdown.matchAll(pattern)) {
    const [, name, part, status, , block] = match;
    const example = examples.get(name) ?? { name };
    if (part === 'request') {
      const [head, ...rest] = block.split(/\n\s*\n/);
      const [method, path] = head.split('\n')[0].trim().split(/\s+/);
      const text = rest.join('\n\n').trim();
      example.request = { method, path, body: text ? JSON.parse(text) : undefined };
    } else {
      example.status = Number(status);
      example.response = JSON.parse(block);
    }
    examples.set(name, example);
  }
  return examples;
}

export const examples = parse(apiDoc);

/** A deep copy of an example's response body. */
export function response<T>(name: string): T {
  const example = examples.get(name);
  if (!example || example.response === undefined) throw new Error(`docs/api.md has no response example '${name}'.`);
  return structuredClone(example.response) as T;
}

export function request(name: string): ExampleRequest {
  const example = examples.get(name);
  if (!example?.request) throw new Error(`docs/api.md has no request example '${name}'.`);
  return structuredClone(example.request);
}

export function status(name: string): number {
  const example = examples.get(name);
  if (!example?.status) throw new Error(`docs/api.md has no response status for '${name}'.`);
  return example.status;
}

// ---- fixtures built on the examples ----
//
// docs/api.md cuts long lists short: the event shows 3 of the 400 guests and 3 of the 46
// tables, and a plan 3 of its assignments. The fixtures below add, in the same shapes, the
// guests and tables that the examples' diffs and assignments name, so the floor plan has
// something to show. Every added item is marked "added for the tests" here.

function guest(id: string, name: string, party: string, age: number, wheelchair = false): Guest {
  return { id, name, party_id: party, age, is_elder: age >= 70, uses_wheelchair: wheelchair };
}

function table(id: string, zone: Table['zone'], x: number, y: number, accessible = false): Table {
  return { id, capacity: 10, zone, accessible, x, y };
}

/** Added for the tests, as they are in data/sample_event.json: the guests the latest-rsvp
 * diff moves (G199-G201) and the two uncles of the apart rule (G081, G375). Then the
 * tables these examples name, at their places in the sample hall. */
const EXTRA_GUESTS: Guest[] = [
  guest('G081', 'Uncle Mahesh', 'P025', 66),
  guest('G199', 'Meera Dubey', 'P056', 58),
  guest('G200', 'Isha Chauhan', 'P057', 38),
  guest('G201', 'Anil Chauhan', 'P057', 39),
  guest('G375', 'Uncle Rakesh', 'P105', 61),
];

const EXTRA_TABLES: Table[] = [
  table('T07', 'normal', 10, 22, true),
  table('T08', 'normal', 20, 22),
  table('T16', 'normal', 20, 32),
  table('T17', 'normal', 30, 32),
  table('T26', 'normal', 40, 42),
  table('T35', 'draughty', 50, 52),
];

/** Added for the tests: where the extra guests sit in plan version 1. */
const EXTRA_SEATS_V1: Record<string, string> = {
  G081: 'T08',
  G199: 'T07',
  G200: 'T16',
  G201: 'T16',
  G375: 'T03',
};

/** The documented event, with the added guests and tables. Its counts stay as documented
 * (400 guests, 410 seats needed): they describe the whole event, not this cut. */
export function eventFixture(): EventData {
  const event = response<EventData>('event');
  event.guests.push(...EXTRA_GUESTS);
  event.tables.push(...EXTRA_TABLES);
  return event;
}

/** The documented late family (G401-G405, party P111), as GET /events returns them after
 * the RSVP: "<party> #1" ..., ages 72, 45, 43, 12 and 9, the first using a wheelchair. */
export function lateGuests(): Guest[] {
  const ages = [72, 45, 43, 12, 9];
  return ages.map((age, i) => guest(`G40${i + 1}`, `Sharma family #${i + 1}`, 'P111', age, i === 0));
}

/** The event after the documented RSVP. */
export function eventAfterRsvpFixture(): EventData {
  const event = eventFixture();
  event.guests.push(...lateGuests());
  return event;
}

/** The documented plan from the solve (version 1), with the added guests' seats. */
export function solvePlanFixture(): Plan {
  const plan = response<Plan>('latest-solve');
  Object.assign(plan.assignments, EXTRA_SEATS_V1);
  return plan;
}

/** The documented plan from the RSVP (version 2): version 1's seats, then its diff. */
export function rsvpPlanFixture(): Plan {
  const plan = response<Plan>('latest-rsvp');
  Object.assign(plan.assignments, EXTRA_SEATS_V1);
  for (const move of plan.diff!.moved) plan.assignments[move.guest] = move.to_table;
  for (const add of plan.diff!.added) plan.assignments[add.guest] = add.table;
  return plan;
}

export function execution(name: string): Execution {
  return response<Execution>(name);
}
