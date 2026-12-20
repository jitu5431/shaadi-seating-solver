// One recorded run of the Path A demonstration (docs/DEMO_CHECKLIST.md): the real UI against
// the SAM CLI's local API (sam local start-api) and DynamoDB Local, through the twelve demo
// steps, on the demo event that scripts/reset_demo.py has just restored. Every step is checked
// against what the API returns and against the independent checks below (the hard rules, the
// score, the diff); nothing expects a particular seating or score. The measurements go to
// DEMO_RUN_OUT as JSON; scripts/check_demo_records.py then compares them with DynamoDB Local.
//
//   scripts/demo_run.sh run-1      # resets, checks the services, runs this, checks the records
import { expect, test, type Page, type Response } from '@playwright/test';
import { createHash } from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { DEMO_API_URL } from '../playwright.demo.config';

const EVENT = process.env.DEMO_EVENT ?? 'demo';
const OUT = process.env.DEMO_RUN_OUT;
const BENCHMARK = 104; // the organiser's exact check on the seed-2026 sample (CLAUDE.md)
const WAIT_MS = 180_000; // the longest a solve or RSVP may take here, cold start included

// The scoring rules, written out again here so the check does not reuse the solver's code:
// backend/src/shaadi/models.py (WHEELCHAIR_SEATS) and config.py (DEFAULT_WEIGHTS).
const ELDER_AGE = 70;
const WHEELCHAIR_SEATS = 2;
const WEIGHTS = { elderNotWarm: 40, partySplit: 60, seatImbalance: 2 };

interface Guest {
  id: string;
  name: string;
  party_id: string;
  age: number;
  uses_wheelchair: boolean;
}
interface Table {
  id: string;
  capacity: number;
  zone: 'warm' | 'normal' | 'draughty';
  accessible: boolean;
}
interface EventBody {
  counts: { guests: number; parties: number; tables: number; rules: number; seatsNeeded: number; seats: number };
  guests: Guest[];
  tables: Table[];
  rules: { type: string; guest_ids: string[] }[];
}
interface Metrics {
  [name: string]: unknown;
  hard_violations: number;
  elders_total: number;
  elders_at_warm: number;
  elders_at_draughty: number;
  wheelchair_total: number;
  wheelchair_at_accessible: number;
  parties_total: number;
  parties_kept_together: number;
  families_split: number;
  elder_warmth_penalty: number;
  party_split_penalty: number;
  seat_imbalance_penalty: number;
}
interface Move {
  guest: string;
  from_table: string;
  to_table: string;
}
interface PlanBody {
  version: number;
  kind: string;
  executionId: string;
  score: number;
  metrics: Metrics;
  party: { name: string; partyId: string; guestIds: string[] } | null;
  diff: { added: { guest: string; table: string }[]; moved: Move[]; moved_count: number } | null;
  assignments: Record<string, string>;
}
interface AttemptSummary {
  attempt: number;
  status: string;
  score: number | null;
  metrics: { solve_seconds?: number; hard_violations?: number; stopped_by?: string };
}
interface ExecutionBody {
  executionId: string;
  kind: string;
  status: string;
  startedAt: string;
  finishedAt: string | null;
  input: { attempts?: number };
  result: { version: number; score: number; movedCount?: number; protectedMoved?: number; stage?: string; attempts: AttemptSummary[] } | null;
  error: string | null;
}

/** What the browser asked the API, and how long each answer took. */
interface Call {
  method: string;
  path: string;
  status: number;
  ms: number;
}

const isElder = (g: Guest) => g.age >= ELDER_AGE;
const seats = (g: Guest) => (g.uses_wheelchair ? WHEELCHAIR_SEATS : 1);

/** Every hard rule a plan breaks, checked from the event and the assignments alone. */
function hardRuleBreaches(event: EventBody, assignments: Record<string, string>): string[] {
  const tables = new Map(event.tables.map((t) => [t.id, t]));
  const guests = new Set(event.guests.map((g) => g.id));
  const breaches = Object.keys(assignments)
    .filter((id) => !guests.has(id))
    .map((id) => `${id} is seated but is not a guest`);
  const load = new Map<string, number>();
  for (const g of event.guests) {
    const table = tables.get(assignments[g.id]);
    if (!table) {
      breaches.push(`${g.id} has no table`);
      continue;
    }
    load.set(table.id, (load.get(table.id) ?? 0) + seats(g));
    if (g.uses_wheelchair && !table.accessible) breaches.push(`${g.id} uses a wheelchair at ${table.id}, which is not accessible`);
    if (isElder(g) && table.zone === 'draughty') breaches.push(`${g.id} is an elder at draughty table ${table.id}`);
  }
  for (const [id, used] of load) {
    const capacity = tables.get(id)!.capacity;
    if (used > capacity) breaches.push(`${id} holds ${used} seat-equivalents, more than its ${capacity}`);
  }
  for (const rule of event.rules.filter((r) => r.type === 'apart')) {
    const [a, b] = rule.guest_ids;
    if (assignments[a] === assignments[b]) breaches.push(`${a} and ${b} must sit apart but share ${assignments[a]}`);
  }
  return breaches;
}

/** The total soft penalty, recomputed from the event and the assignments alone. */
function softPenalty(event: EventBody, assignments: Record<string, string>) {
  const zone = new Map(event.tables.map((t) => [t.id, t.zone]));
  let elder = 0;
  for (const g of event.guests.filter(isElder)) {
    if (zone.get(assignments[g.id]) === 'normal') elder += WEIGHTS.elderNotWarm * (1 + Math.floor((g.age - ELDER_AGE) / 5));
  }
  const partyTables = new Map<string, Set<string>>();
  for (const g of event.guests) partyTables.set(g.party_id, (partyTables.get(g.party_id) ?? new Set()).add(assignments[g.id]));
  let split = 0;
  for (const tables of partyTables.values()) split += WEIGHTS.partySplit * Math.max(0, tables.size - 1);
  const load = new Map(event.tables.map((t) => [t.id, 0]));
  for (const g of event.guests) load.set(assignments[g.id], load.get(assignments[g.id])! + seats(g));
  const loads = [...load.values()];
  const total = loads.reduce((a, b) => a + b, 0);
  const n = loads.length;
  const [q, r] = [Math.floor(total / n), total % n];
  const minimum = (n - r) * q * q + r * (q + 1) * (q + 1);
  const imbalance = WEIGHTS.seatImbalance * (loads.reduce((a, l) => a + l * l, 0) - minimum);
  return { elder, split, imbalance, total: elder + split + imbalance };
}

/** A fingerprint of a plan's seating, the same as scripts/check_demo_records.py computes. */
function digest(assignments: Record<string, string>): string {
  const lines = Object.keys(assignments)
    .sort()
    .map((g) => `${g}=${assignments[g]}`);
  return createHash('sha256').update(lines.join('\n')).digest('hex');
}

/** The share the page should show: floor to hundredths, as formatShare does. */
function share(part: number, whole: number): string {
  if (part >= whole) return '100%';
  return `${Number((Math.floor((part * 10000) / whole) / 100).toFixed(2))}%`;
}

const escape = (text: string) => text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
const tile = (page: Page, name: string) => page.getByRole('group', { name, exact: true }).locator('.tile-number');

test('the Path A demonstration, end to end', async ({ page, request }) => {
  const calls: Call[] = [];
  const problems: string[] = [];
  const run: Record<string, unknown> = { event: EVENT, api: DEMO_API_URL, startedAt: new Date().toISOString() };
  const save = () => OUT && writeFileSync(OUT, JSON.stringify({ ...run, calls, problems }, null, 2) + '\n');

  page.on('requestfinished', async (req) => {
    if (!req.url().startsWith(DEMO_API_URL)) return;
    const response = await req.response();
    calls.push({ method: req.method(), path: new URL(req.url()).pathname, status: response?.status() ?? 0, ms: Math.round(req.timing().responseEnd) });
  });
  page.on('requestfailed', (req) => problems.push(`request failed: ${req.method()} ${new URL(req.url()).pathname} (${req.failure()?.errorText})`));
  page.on('console', (msg) => {
    // The browser also logs each error status as "Failed to load resource"; calls has those.
    if (msg.text().startsWith('Failed to load resource')) return;
    if (msg.type() === 'error' || msg.type() === 'warning') problems.push(`console ${msg.type()}: ${msg.text()}`);
  });
  page.on('pageerror', (error) => problems.push(`page error: ${error.message}`));

  async function api<T>(path: string, status = 200): Promise<T> {
    const response = await request.get(`${DEMO_API_URL}${path}`);
    expect(response.status(), `GET ${path}`).toBe(status);
    return (await response.json()) as T;
  }
  /** Clicks, then times the request it starts and the page's answer, in this browser. */
  async function timed(click: () => Promise<void>, path: string, shown: () => Promise<void>) {
    const posted = page.waitForResponse((r: Response) => r.request().method() === 'POST' && new URL(r.url()).pathname === path, {
      timeout: WAIT_MS,
    });
    const start = Date.now();
    await click();
    const response = await posted;
    const answered = Date.now();
    await shown();
    const done = Date.now();
    const accepted = (await response.json()) as ExecutionBody;
    return { status: response.status(), executionId: accepted.executionId, postMs: answered - start, uiMs: done - start };
  }

  // ---- Before the run: the services, and the event as reset_demo.py left it.
  const healthStart = Date.now();
  const health = await api<{ store: string; workflow: string; access: string }>('/health');
  run.healthMs = Date.now() - healthStart;
  expect(health.store).toBe('dynamodb');
  expect(health.workflow).toBe('local');
  run.health = health;
  const original = await api<EventBody>(`/events/${EVENT}`);
  expect(original.counts).toEqual({ guests: 400, parties: 110, tables: 46, rules: 1, seatsNeeded: 410, seats: 460 });
  await api(`/events/${EVENT}/plans/latest`, 404);
  run.initialGuests = original.counts.guests;

  await page.goto(`/?event=${EVENT}`);
  const stats = page.getByRole('list', { name: 'The event in numbers' });
  for (const text of ['400Guests', '46Tables', '20Elderly guests', '10Wheelchair users', '460Seat-equivalents']) {
    await expect(stats).toContainText(text);
  }
  await expect(page.locator('.chip')).toHaveCount(0);

  // ---- 1. Initial seating optimisation.
  const saved1 = page.locator('[data-outcome="saved"]', { hasText: 'Saved as plan version 1.' });
  const solve = await timed(
    () => page.getByRole('button', { name: 'Generate seating plan' }).click(),
    `/events/${EVENT}/solve`,
    () => saved1.waitFor({ timeout: WAIT_MS }),
  );
  expect(solve.status).toBe(202);
  const solveRun = await api<ExecutionBody>(`/executions/${solve.executionId}`);
  expect(solveRun.status).toBe('SUCCEEDED');
  const plan1 = await api<PlanBody>(`/events/${EVENT}/plans/latest`);
  expect(plan1.version).toBe(1);
  expect(plan1.executionId).toBe(solve.executionId);
  const solveTimes = solveRun.result!.attempts.map((a) => a.metrics.solve_seconds ?? 0);
  run.solve = {
    executionId: solve.executionId,
    postMs: solve.postMs,
    uiMs: solve.uiMs,
    uiElapsed: await page.locator('.run-elapsed-value').textContent(),
    attempts: solveRun.result!.attempts.length,
    attemptScores: solveRun.result!.attempts.map((a) => a.score),
    attemptSolveSeconds: solveTimes,
    solverSecondsMax: Math.max(...solveTimes),
    workflowStartedAt: solveRun.startedAt,
    workflowFinishedAt: solveRun.finishedAt,
  };

  // ---- 2. Every hard rule: on the page, and checked independently from the saved plan.
  await expect(tile(page, 'Guests seated')).toHaveText('400 of 400');
  await expect(tile(page, 'Hard violations')).toHaveText('0');
  await expect(tile(page, 'Wheelchair accessibility')).toHaveText('10 of 10');
  await expect(page.locator('.rule-badge[data-ok="false"]')).toHaveCount(0);
  await expect(page.locator('.chip')).toHaveCount(400);
  await expect(page.locator('.table-card[data-zone="draughty"] .chip[data-elder="true"]')).toHaveCount(0);
  await expect(page.locator('.table-card[data-accessible="true"] .chip[data-wheelchair="true"]')).toHaveCount(10);
  const breaches1 = hardRuleBreaches(original, plan1.assignments);
  expect(breaches1).toEqual([]);
  expect(plan1.metrics.hard_violations).toBe(0);

  // ---- 3. The score: the page, the saved plan and an independent recomputation agree.
  const score1 = softPenalty(original, plan1.assignments);
  expect(score1.total).toBe(plan1.score);
  expect([score1.elder, score1.split, score1.imbalance]).toEqual([
    plan1.metrics.elder_warmth_penalty,
    plan1.metrics.party_split_penalty,
    plan1.metrics.seat_imbalance_penalty,
  ]);
  await expect(tile(page, 'Total soft penalty')).toHaveText(String(plan1.score));
  await expect(page.getByTestId('benchmark')).toHaveText(`Sample benchmark 104 · this plan ${plan1.score} · gap ${plan1.score - BENCHMARK}`);
  const m1 = plan1.metrics;
  run.plan1 = {
    score: plan1.score,
    gapToBenchmark: plan1.score - BENCHMARK,
    penalties: score1,
    hardViolations: m1.hard_violations,
    independentBreaches: breaches1.length,
    eldersWarm: `${m1.elders_at_warm} of ${m1.elders_total}`,
    eldersDraughty: m1.elders_at_draughty,
    wheelchairAccessible: `${m1.wheelchair_at_accessible} of ${m1.wheelchair_total}`,
    familiesTogether: `${m1.parties_kept_together} of ${m1.parties_total}`,
    familiesSplit: m1.families_split,
    occupancy: m1.occupancy,
    digest: digest(plan1.assignments),
  };
  save();

  // ---- 4. Find a guest by name and see their family highlighted.
  const nameCount = new Map<string, number>();
  for (const g of original.guests) nameCount.set(g.name, (nameCount.get(g.name) ?? 0) + 1);
  const party = (g: Guest) => original.guests.filter((o) => o.party_id === g.party_id);
  const unique = (g: Guest) => nameCount.get(g.name) === 1 && party(g).length >= 4;
  const guest = original.guests.find((g) => unique(g) && isElder(g)) ?? original.guests.find(unique)!;
  const family = party(guest);
  const search = page.getByRole('combobox', { name: 'Find a guest or table' });
  await search.fill(guest.name.toLowerCase());
  await page.locator('.search-option', { has: page.locator('.search-option-label', { hasText: new RegExp(`^${escape(guest.name)}$`) }) }).click();
  await expect(page.locator(`.chip[data-guest="${guest.id}"]`)).toHaveAttribute('data-selected', 'guest');
  await expect(page.locator('.chip[data-selected="guest"], .chip[data-selected="family"]')).toHaveCount(family.length);
  const selection = page.getByRole('region', { name: 'Selection' });
  await expect(selection).toContainText(`Family ${guest.party_id} · ${family.length} members`);
  run.search = { guest: guest.id, party: guest.party_id, familySize: family.length, tables: [...new Set(family.map((g) => plan1.assignments[g.id]))] };
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await expect(selection).toHaveCount(0);

  // ---- 5. The two uncles, at different tables.
  const [a, b] = original.rules.find((r) => r.type === 'apart')!.guest_ids;
  expect(plan1.assignments[a]).not.toBe(plan1.assignments[b]);
  await page.getByRole('button', { name: /Uncles apart: OK/ }).click();
  await expect(page.locator('.chip[data-selected="match"]')).toHaveCount(2);
  for (const uncle of [a, b]) {
    await expect(page.locator(`.table-card[data-table="${plan1.assignments[uncle]}"] .chip[data-guest="${uncle}"]`)).toHaveAttribute('data-selected', 'match');
  }
  await page.getByRole('button', { name: /Uncles apart: OK/ }).click();
  run.uncles = { [a]: plan1.assignments[a], [b]: plan1.assignments[b] };

  // ---- 6. The Sharma family's late RSVP.
  await page.getByRole('button', { name: 'Use an example' }).click();
  await expect(page.getByRole('textbox', { name: 'Party name' })).toHaveValue('Sharma family');
  const saved2 = page.locator('[data-outcome="saved"]', { hasText: 'Saved as plan version 2: “Sharma family” is seated.' });
  const rsvp = await timed(
    () => page.getByRole('button', { name: 'Add late RSVP' }).click(),
    `/events/${EVENT}/rsvp`,
    () => saved2.waitFor({ timeout: WAIT_MS }),
  );
  expect(rsvp.status).toBe(202);
  const rsvpRun = await api<ExecutionBody>(`/executions/${rsvp.executionId}`);
  expect(rsvpRun.status).toBe('SUCCEEDED');
  const plan2 = await api<PlanBody>(`/events/${EVENT}/plans/latest`);
  const updated = await api<EventBody>(`/events/${EVENT}`);
  expect(plan2.version).toBe(2);
  expect(plan2.executionId).toBe(rsvp.executionId);
  expect(updated.counts.guests).toBe(405);
  const breaches2 = hardRuleBreaches(updated, plan2.assignments);
  expect(breaches2).toEqual([]);
  const score2 = softPenalty(updated, plan2.assignments);
  expect(score2.total).toBe(plan2.score);

  // ---- 7 and 8. Preservation and the moved guests, from the two saved plans alone, then
  // compared with the API's diff, the run's own counts and the page.
  const before = plan1.assignments;
  const after = plan2.assignments;
  const added = Object.keys(after).filter((g) => !(g in before));
  const removed = Object.keys(before).filter((g) => !(g in after));
  const moved = Object.keys(before).filter((g) => g in after && before[g] !== after[g]);
  const stillHere = Object.keys(before).length - removed.length;
  const unchanged = stillHere - moved.length;
  const guests = new Map(updated.guests.map((g) => [g.id, g]));
  const protectedMoved = moved.filter((g) => isElder(guests.get(g)!) || guests.get(g)!.uses_wheelchair);
  expect(added.sort()).toEqual([...plan2.party!.guestIds].sort());

  const { diff } = await api<{ diff: { added: { guest: string }[]; moved: Move[]; removed: unknown[] } }>(`/events/${EVENT}/diff?from=1&to=2`);
  expect(diff.moved.map((m) => m.guest).sort()).toEqual([...moved].sort());
  for (const m of diff.moved) expect([m.from_table, m.to_table]).toEqual([before[m.guest], after[m.guest]]);
  expect(diff.added.map((x) => x.guest).sort()).toEqual([...added].sort());
  expect(diff.removed).toHaveLength(removed.length);
  expect(plan2.diff!.moved_count).toBe(moved.length);
  expect(rsvpRun.result!.movedCount).toBe(moved.length);
  expect(rsvpRun.result!.protectedMoved).toBe(protectedMoved.length);

  const panel = page.getByTestId('comparison');
  const stat = (name: string) => panel.locator(`.hero-stats li[data-stat="${name}"] .hero-stat-value`);
  await expect(page.getByTestId('preserved').locator('.hero-number')).toHaveText(share(unchanged, stillHere));
  await expect(stat('added')).toHaveText(`+${added.length}`);
  await expect(stat('unchanged')).toHaveText(String(unchanged));
  await expect(stat('moved')).toHaveText(String(moved.length));
  await expect(stat('protected')).toHaveText(String(protectedMoved.length));
  await expect(stat('violations')).toHaveText('0');
  await expect(panel.getByRole('list', { name: 'Moved guests' }).getByRole('listitem')).toHaveCount(moved.length);
  for (const m of diff.moved) {
    await expect(panel.locator(`.move[data-guest="${m.guest}"] .sr-only`)).toHaveText(`, from ${m.from_table} to ${m.to_table}`);
    await expect(page.locator(`.table-card[data-table="${m.to_table}"] .chip[data-guest="${m.guest}"][data-moved="true"]`)).toHaveCount(1);
  }
  await expect(page.locator('.chip[data-moved="true"]')).toHaveCount(moved.length);
  await expect(page.locator('.chip[data-new="true"]')).toHaveCount(added.length);
  await expect(page.locator('.chip')).toHaveCount(405);
  await expect(page.locator('.rule-badge[data-ok="false"]')).toHaveCount(0);

  const rsvpTimes = rsvpRun.result!.attempts.map((x) => x.metrics.solve_seconds ?? 0);
  const m2 = plan2.metrics;
  run.rsvp = {
    executionId: rsvp.executionId,
    postMs: rsvp.postMs,
    uiMs: rsvp.uiMs,
    uiElapsed: await page.locator('.run-elapsed-value').textContent(),
    attempts: rsvpRun.result!.attempts.length,
    attemptSolveSeconds: rsvpTimes,
    solverSecondsMax: Math.max(...rsvpTimes),
    stage: rsvpRun.result!.stage,
    partyTables: [...new Set(added.map((g) => after[g]))].sort(),
    workflowStartedAt: rsvpRun.startedAt,
    workflowFinishedAt: rsvpRun.finishedAt,
  };
  run.plan2 = {
    score: plan2.score,
    penalties: score2,
    hardViolations: m2.hard_violations,
    independentBreaches: breaches2.length,
    finalGuests: updated.counts.guests,
    added: added.length,
    moved: diff.moved,
    movedCount: moved.length,
    unchanged,
    stillAttending: stillHere,
    preservedPct: (unchanged * 100) / stillHere,
    preservedShown: share(unchanged, stillHere),
    protectedMoved: protectedMoved.length,
    eldersWarm: `${m2.elders_at_warm} of ${m2.elders_total}`,
    wheelchairAccessible: `${m2.wheelchair_at_accessible} of ${m2.wheelchair_total}`,
    familiesTogether: `${m2.parties_kept_together} of ${m2.parties_total}`,
    digest: digest(plan2.assignments),
    partyGuestIds: plan2.party!.guestIds,
  };
  save();

  // ---- 9. After a page refresh: the same plan, the same comparison.
  await page.reload();
  await expect(page.getByRole('heading', { name: /Seating quality/ })).toContainText('plan version 2');
  await expect(page.getByTestId('preserved').locator('.hero-number')).toHaveText(share(unchanged, stillHere));
  await expect(stat('moved')).toHaveText(String(moved.length));
  await expect(page.locator('.chip')).toHaveCount(405);
  await expect(page.locator('.chip[data-moved="true"]')).toHaveCount(moved.length);
  await expect(page.locator('.chip[data-new="true"]')).toHaveCount(added.length);

  // ---- 10. The prepared impossible request: 16 more wheelchair users.
  await page.getByRole('button', { name: 'Try an impossible request' }).click();
  await expect(page.getByRole('textbox', { name: 'Party name' })).toHaveValue('Wheelchair group');
  const alert = page.getByRole('alert');
  const refused = await timed(
    () => page.getByRole('button', { name: 'Add late RSVP' }).click(),
    `/events/${EVENT}/rsvp`,
    () => alert.getByRole('heading', { name: '“Wheelchair group” could not be seated' }).waitFor({ timeout: WAIT_MS }),
  );
  await expect(alert).toContainText('Not enough accessible space');
  await expect(alert).toContainText('Nothing was saved: the previous plan is unchanged.');
  const refusedRun = await api<ExecutionBody>(`/executions/${refused.executionId}`);
  expect(refusedRun.status).toBe('FAILED');
  run.infeasible = {
    executionId: refused.executionId,
    postStatus: refused.status,
    postMs: refused.postMs,
    uiMs: refused.uiMs,
    status: refusedRun.status,
    message: refusedRun.error,
  };

  // ---- 11. The accepted plan is untouched: the page, the API and the event.
  await expect(page.getByRole('heading', { name: /Seating quality/ })).toContainText('plan version 2');
  await expect(page.locator('.chip')).toHaveCount(405);
  const kept = await api<PlanBody>(`/events/${EVENT}/plans/latest`);
  expect(kept.version).toBe(2);
  expect(kept.executionId).toBe(plan2.executionId);
  expect(digest(kept.assignments)).toBe(digest(plan2.assignments));
  expect((await api<EventBody>(`/events/${EVENT}`)).counts.guests).toBe(405);

  // Step 12, the records in DynamoDB Local, is checked by scripts/check_demo_records.py.
  run.finishedAt = new Date().toISOString();
  run.executions = [solve.executionId, rsvp.executionId, refused.executionId];
  save();
});
