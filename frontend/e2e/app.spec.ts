// The UI against the real local API (scripts/dev_server.py, in memory, no AWS). Every test
// seeds its own copy of the 400-guest sample event, then checks what the page shows against
// what the API itself returns: nothing here expects a particular seating or score.
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { API_URL } from '../playwright.config';

interface Guest {
  id: string;
  name: string;
  party_id: string;
  is_elder: boolean;
  uses_wheelchair: boolean;
}
interface EventBody {
  guests: Guest[];
  tables: { id: string; accessible: boolean }[];
  rules: { type: string; guest_ids: string[] }[];
}
interface PlanBody {
  version: number;
  executionId: string;
  score: number;
  assignments: Record<string, string>;
}
interface DiffBody {
  diff: {
    added: { guest: string; table: string }[];
    moved: { guest: string; from_table: string; to_table: string }[];
    removed: { guest: string; table: string }[];
  };
}

async function newEvent(request: APIRequestContext, name: string): Promise<string> {
  const id = `e2e-${name}-${Date.now().toString(36)}`;
  const seeded = await request.post(`${API_URL}/events/${id}/seed`);
  expect(seeded.status()).toBe(200);
  return id;
}

async function api<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(`${API_URL}${path}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

async function generatePlan(page: Page) {
  await page.getByRole('button', { name: 'Generate seating plan' }).click();
  await expect(page.locator('[data-outcome="saved"]')).toContainText('Saved as plan version 1.');
}

async function fillParty(page: Page, party: string, guests: { age: number; wheelchair?: boolean }[]) {
  await page.getByRole('textbox', { name: 'Party name' }).fill(party);
  for (let i = 1; i < guests.length; i++) await page.getByRole('button', { name: 'Add a guest' }).click();
  for (const [i, guest] of guests.entries()) {
    await page.getByRole('spinbutton', { name: `Guest ${i + 1} age` }).fill(String(guest.age));
    if (guest.wheelchair) await page.getByRole('checkbox', { name: `Guest ${i + 1} uses a wheelchair` }).check();
  }
}

/** The share the page should show: floor to hundredths, as formatShare does. */
function share(part: number, whole: number): string {
  if (part >= whole) return '100%';
  return `${Number((Math.floor((part * 10000) / whole) / 100).toFixed(2))}%`;
}

const tile = (page: Page, name: string) => page.getByRole('group', { name, exact: true }).locator('.tile-number');

test('S1: generates a plan that keeps every hard rule', async ({ page, request }) => {
  const id = await newEvent(request, 'solve');
  await page.goto(`/?event=${id}`);
  await expect(page.getByText('New here?')).toBeVisible();
  const stats = page.getByRole('list', { name: 'The event in numbers' });
  for (const text of ['400Guests', '46Tables', '20Elderly guests', '10Wheelchair users', '460Seat-equivalents']) {
    await expect(stats).toContainText(text);
  }
  await expect(page.locator('.table-card')).toHaveCount(46);
  await expect(page.locator('.chip')).toHaveCount(0);

  await page.getByRole('button', { name: 'Generate seating plan' }).click();
  await expect(page.locator('.step-label', { hasText: 'Optimizing seating — 4 attempts' })).toBeVisible();
  await expect(page.locator('[data-outcome="saved"]')).toContainText('Saved as plan version 1.');
  await expect(page.locator('.run-elapsed-value')).toHaveText(/^\d+\.\d\d s$/);

  await expect(tile(page, 'Guests seated')).toHaveText('400 of 400');
  await expect(tile(page, 'Hard violations')).toHaveText('0');
  await expect(tile(page, 'Wheelchair accessibility')).toHaveText('10 of 10');
  await expect(page.locator('.rule-badge[data-ok="false"]')).toHaveCount(0);
  for (const name of ['Everyone seated: OK', 'No elders in the draught: OK', 'Wheelchair users at accessible tables: OK', 'Uncles apart: OK']) {
    await expect(page.getByRole('button', { name: new RegExp(name) })).toBeVisible();
  }
  await expect(page.locator('.chip')).toHaveCount(400);
  await expect(page.locator('.table-card[data-zone="draughty"] .chip[data-elder="true"]')).toHaveCount(0);
  await expect(page.locator('.chip[data-wheelchair="true"]')).toHaveCount(10);
  await expect(page.locator('.table-card[data-accessible="true"] .chip[data-wheelchair="true"]')).toHaveCount(10);

  // The score as the API saved it, and the sample benchmark beside it.
  const plan = await api<PlanBody>(request, `/events/${id}/plans/latest`);
  await expect(tile(page, 'Total soft penalty')).toHaveText(String(plan.score));
  await expect(page.getByTestId('benchmark')).toHaveText(`Sample benchmark 104 · this plan ${plan.score} · gap ${plan.score - 104}`);
  test.info().annotations.push({ type: 'score', description: `total soft penalty ${plan.score} (benchmark 104)` });

  await page.getByText('Solver details').click();
  const attempts = page.getByRole('region', { name: 'Attempts compared' });
  await expect(attempts.locator('tbody tr')).toHaveCount(4);
  await expect(attempts.locator('tbody tr[data-selected]')).toHaveCount(1);
  for (const name of ['Best', 'Median', 'Worst']) {
    await expect(attempts.getByRole('group', { name }).locator('.tile-number')).toHaveText(/^\d+(\.\d)?$/);
  }
});

test('S2: seats a late family and shows how much of the seating stayed', async ({ page, request }) => {
  const id = await newEvent(request, 'rsvp');
  await page.goto(`/?event=${id}`);
  await generatePlan(page);

  await page.getByRole('button', { name: 'Use an example' }).click();
  await expect(page.getByRole('textbox', { name: 'Party name' })).toHaveValue('Sharma family');
  await page.getByRole('button', { name: 'Add late RSVP' }).click();
  await expect(page.locator('[data-outcome="saved"]')).toContainText('Saved as plan version 2: “Sharma family” is seated.');
  const panel = page.getByTestId('comparison');
  await expect(panel).toBeVisible();

  // What the API saved, independently of the page.
  const plan = await api<PlanBody>(request, `/events/${id}/plans/latest`);
  const { diff } = await api<DiffBody>(request, `/events/${id}/diff?from=1&to=2`);
  const event = await api<EventBody>(request, `/events/${id}`);
  expect(plan.version).toBe(2);
  expect(diff.added).toHaveLength(5);
  const guests = new Map(event.guests.map((g) => [g.id, g]));
  const seatedBefore = Object.keys(plan.assignments).length - diff.added.length + diff.removed.length;
  const stillAttending = seatedBefore - diff.removed.length;
  const unchanged = stillAttending - diff.moved.length;
  const protectedMoved = diff.moved.filter((m) => guests.get(m.guest)?.is_elder || guests.get(m.guest)?.uses_wheelchair).length;
  test.info().annotations.push({
    type: 'rsvp',
    description: `${diff.moved.length} moved, ${unchanged} of ${stillAttending} unchanged (${share(unchanged, stillAttending)}), ${protectedMoved} protected moved`,
  });

  await expect(page.getByTestId('preserved').locator('.hero-number')).toHaveText(share(unchanged, stillAttending));
  const stat = (name: string) => panel.locator(`.hero-stats li[data-stat="${name}"] .hero-stat-value`);
  await expect(stat('added')).toHaveText('+5');
  await expect(stat('unchanged')).toHaveText(String(unchanged));
  await expect(stat('moved')).toHaveText(String(diff.moved.length));
  await expect(stat('protected')).toHaveText(String(protectedMoved));
  await expect(stat('violations')).toHaveText('0');
  await expect(panel.locator('.comparison-versions')).toHaveText('Plan version 1 to version 2');
  await expect(panel.locator('figcaption')).toContainText(`${unchanged} stayed at their table`);
  await expect(page.locator('.rule-badge[data-ok="false"]')).toHaveCount(0);

  // Every moved guest, as the diff has them, on the list and at their new table.
  const moves = panel.getByRole('list', { name: 'Moved guests' }).getByRole('listitem');
  await expect(moves).toHaveCount(diff.moved.length);
  for (const move of diff.moved) {
    const item = panel.locator(`.move[data-guest="${move.guest}"]`);
    await expect(item.locator('.sr-only')).toHaveText(`, from ${move.from_table} to ${move.to_table}`);
    await expect(page.locator(`.table-card[data-table="${move.to_table}"] .chip[data-guest="${move.guest}"][data-moved="true"]`)).toHaveCount(1);
  }
  await expect(page.locator('.chip[data-moved="true"]')).toHaveCount(diff.moved.length);
  await expect(page.locator('.chip[data-new="true"]')).toHaveCount(5);
  await expect(page.locator('.chip')).toHaveCount(405);

  // Before and after.
  if (diff.moved.length > 0) {
    const first = diff.moved[0];
    await page.locator('.segment', { hasText: 'Before RSVP' }).click();
    await expect(page.getByText('Plan version 1, before the late RSVP')).toBeVisible();
    await expect(page.locator(`.table-card[data-table="${first.from_table}"] .chip[data-guest="${first.guest}"]`)).toHaveCount(1);
    await expect(page.locator('.chip')).toHaveCount(400);
  }
  await panel.getByRole('button', { name: 'Show the affected tables on the floor plan' }).click();
  await expect(page.getByText('Plan version 2, after the late RSVP')).toBeVisible();
  await expect(page.getByRole('checkbox', { name: /Show affected tables only/ })).toBeChecked();
  const affected = new Set([...diff.moved.flatMap((m) => [m.from_table, m.to_table]), ...diff.added.map((a) => a.table)]);
  await expect(page.locator('.table-card:not(.ghost)')).toHaveCount(affected.size);
});

test('S3: says why a late party cannot be seated and keeps the plan', async ({ page, request }) => {
  const id = await newEvent(request, 'infeasible');
  await page.goto(`/?event=${id}`);
  await generatePlan(page);
  const before = await api<PlanBody>(request, `/events/${id}/plans/latest`);

  // 16 more wheelchair users need 32 seats at accessible tables; with the 10 already
  // seated that is 52, and the 5 accessible tables hold 50.
  await fillParty(page, 'Wheelchair group', Array.from({ length: 16 }, () => ({ age: 40, wheelchair: true })));
  await page.getByRole('button', { name: 'Add late RSVP' }).click();

  const alert = page.getByRole('alert');
  await expect(alert.getByRole('heading')).toHaveText('“Wheelchair group” could not be seated');
  await expect(alert).toContainText('Not enough accessible space');
  await expect(alert).toContainText('Nothing was saved: the previous plan is unchanged.');
  await expect(page.getByRole('heading', { name: /Seating quality/ })).toContainText('plan version 1');
  await expect(page.locator('.chip')).toHaveCount(400);
  await expect(page.locator('.chip[data-moved="true"], .chip[data-new="true"]')).toHaveCount(0);
  await expect(page.getByTestId('comparison')).toHaveCount(0);

  const after = await api<PlanBody>(request, `/events/${id}/plans/latest`);
  expect(after.version).toBe(1);
  expect(after.executionId).toBe(before.executionId);
});

test('S4: finds guests and families, the two uncles and an accessible table, and prints', async ({ page, request }) => {
  const id = await newEvent(request, 'explore');
  await page.goto(`/?event=${id}`);
  await generatePlan(page);
  const plan = await api<PlanBody>(request, `/events/${id}/plans/latest`);
  const event = await api<EventBody>(request, `/events/${id}`);
  const name = new Map(event.guests.map((g) => [g.id, g.name]));
  const [a, b] = event.rules.find((r) => r.type === 'apart')!.guest_ids;
  const selection = page.getByRole('region', { name: 'Selection' });

  // Search: the uncle, then his apart rule in words, with the other uncle's actual table.
  const search = page.getByRole('combobox', { name: 'Find a guest or table' });
  await search.fill(name.get(a)!.toLowerCase().slice(0, 9));
  await expect(page.getByRole('option', { name: new RegExp(name.get(a)!) })).toBeVisible();
  await page.getByRole('option', { name: new RegExp(name.get(a)!) }).click();
  await expect(page.locator(`.chip[data-guest="${a}"]`)).toHaveAttribute('data-selected', 'guest');
  await expect(selection).toContainText(`Seated apart from ${name.get(b)} (at ${plan.assignments[b]}) because of an explicit seating rule.`);
  await page.keyboard.press('Escape'); // the first Escape clears the search box
  await expect(search).toHaveValue('');
  await page.keyboard.press('Escape'); // the next one, the selection
  await expect(selection).toHaveCount(0);

  // A family: every member lit up, wherever they sit.
  const parties = new Map<string, string[]>();
  for (const g of event.guests) parties.set(g.party_id, [...(parties.get(g.party_id) ?? []), g.id]);
  const [partyId, members] = [...parties].find(([, ids]) => ids.length >= 4)!;
  await page.locator(`.chip[data-guest="${members[0]}"] .chip-button`).click();
  await expect(page.locator('.chip[data-selected="guest"], .chip[data-selected="family"]')).toHaveCount(members.length);
  await expect(selection).toContainText(`Family ${partyId} · ${members.length} members`);
  await expect(page.locator('.chip[data-dimmed]')).toHaveCount(400 - members.length);
  await page.keyboard.press('Escape');
  await expect(page.locator('.chip[data-dimmed]')).toHaveCount(0);

  // The uncles-apart badge: both uncles at their actual, different tables.
  await page.getByRole('button', { name: /Uncles apart: OK/ }).click();
  await expect(page.locator('.chip[data-selected="match"]')).toHaveCount(2);
  for (const uncle of [a, b]) {
    await expect(page.locator(`.table-card[data-table="${plan.assignments[uncle]}"] .chip[data-guest="${uncle}"]`)).toHaveAttribute(
      'data-selected',
      'match',
    );
  }
  expect(plan.assignments[a]).not.toBe(plan.assignments[b]);
  await expect(selection).toContainText(`${name.get(a)} (${plan.assignments[a]}) and ${name.get(b)} (${plan.assignments[b]}) sit at different tables`);
  await page.getByRole('button', { name: /Uncles apart: OK/ }).click();

  // An accessible table, explained from the sample hall's layout.
  const accessible = event.tables.find((t) => t.accessible)!.id;
  await page.locator(`.table-card[data-table="${accessible}"] .table-button`).click();
  await expect(selection).toContainText('This table has step-free access: it is within 6.5 m of the step-free route from the main entrance.');
  await page.keyboard.press('Escape');

  // Print: the button opens the browser's print, and the printout is the seating chart alone.
  await page.evaluate(() => {
    (window as unknown as { printed: number }).printed = 0;
    window.print = () => {
      (window as unknown as { printed: number }).printed += 1;
    };
  });
  await page.getByRole('button', { name: 'Print seating chart' }).click();
  expect(await page.evaluate(() => (window as unknown as { printed: number }).printed)).toBe(1);
  await page.emulateMedia({ media: 'print' });
  await expect(page.locator('.print-chart')).toBeVisible();
  await expect(page.locator('.print-table')).toHaveCount(46);
  await expect(page.locator('.print-chart')).toContainText('plan version 1');
  await expect(page.locator('.floor')).toBeHidden();
  await expect(page.locator('.print-chart')).not.toContainText(/wheelchair|elder|apart|penalty/i);
});

test('offers the sample guests for an event that does not exist yet', async ({ page }) => {
  const id = `e2e-new-${Date.now().toString(36)}`;
  await page.goto(`/?event=${id}`);
  await expect(page.getByRole('heading', { name: `There is no event called “${id}” yet` })).toBeVisible();
  await page.getByRole('button', { name: 'Load the sample guests' }).click();
  await expect(page.getByRole('list', { name: 'The event in numbers' })).toContainText('400Guests');
  await expect(page.getByRole('button', { name: 'Generate seating plan' })).toBeEnabled();
});
