// The UI against the real local API: a solve, a late RSVP that moves guests, and one that
// cannot be seated. Every test seeds its own copy of the 400-guest sample event.
import { expect, test, type APIRequestContext, type Page } from '@playwright/test';
import { API_URL } from '../playwright.config';

async function newEvent(request: APIRequestContext, name: string): Promise<string> {
  const id = `e2e-${name}-${Date.now().toString(36)}`;
  const seeded = await request.post(`${API_URL}/events/${id}/seed`);
  expect(seeded.status()).toBe(200);
  return id;
}

async function generatePlan(page: Page) {
  await page.getByRole('button', { name: 'Generate seating plan' }).click();
  await expect(page.getByText('Saved as plan version 1')).toBeVisible();
}

async function fillParty(page: Page, party: string, guests: { age: number; wheelchair?: boolean }[]) {
  await page.getByRole('textbox', { name: 'Party name' }).fill(party);
  for (let i = 1; i < guests.length; i++) await page.getByRole('button', { name: 'Add a guest' }).click();
  for (const [i, guest] of guests.entries()) {
    await page.getByRole('spinbutton', { name: `Guest ${i + 1} age` }).fill(String(guest.age));
    if (guest.wheelchair) await page.getByRole('checkbox', { name: `Guest ${i + 1} uses a wheelchair` }).check();
  }
}

test('generates a seating plan with 0 hard violations', async ({ page, request }) => {
  const id = await newEvent(request, 'solve');
  await page.goto(`/?event=${id}`);
  await expect(page.getByText('New here?')).toBeVisible();
  const stats = page.getByRole('list', { name: 'The event in numbers' });
  await expect(stats).toContainText('400Guests');
  await expect(stats).toContainText('46Tables');
  await expect(stats).toContainText('20Elders');
  await expect(stats).toContainText('10Wheelchair users');
  await expect(page.locator('.table-card')).toHaveCount(46);
  await expect(page.locator('.chip')).toHaveCount(0);

  await page.getByRole('button', { name: 'Generate seating plan' }).click();
  await expect(page.getByText('Solving 8 attempts in parallel')).toBeVisible();
  await expect(page.getByText('Saved as plan version 1')).toBeVisible();

  await expect(page.getByRole('group', { name: 'Hard violations' }).locator('.tile-number')).toHaveText('0');
  await expect(page.getByText('Uncles apart: OK')).toBeVisible();
  await expect(page.getByText('No elders in the draught: OK')).toBeVisible();
  await expect(page.getByText('Wheelchair users at accessible tables: OK')).toBeVisible();
  await expect(page.locator('.rule-badge[data-ok="false"]')).toHaveCount(0);
  await expect(page.locator('.chip')).toHaveCount(400);
  await expect(page.locator('.table-card[data-zone="warm"]')).toHaveCount(6);
  await expect(page.locator('.table-card[data-zone="draughty"]')).toHaveCount(8);
  await expect(page.locator('.table-card[data-zone="draughty"] .chip[data-elder="true"]')).toHaveCount(0);
  const attempts = page.getByRole('region', { name: 'Attempts compared' });
  await expect(attempts).toContainText('8 attempts ran in parallel');
  for (const name of ['Best', 'Median', 'Worst']) {
    await expect(attempts.getByRole('group', { name }).locator('.tile-number')).toHaveText(/^\d+(\.\d)?$/);
  }
});

test('adds a late RSVP and highlights the guests who moved', async ({ page, request }) => {
  const id = await newEvent(request, 'rsvp');
  await page.goto(`/?event=${id}`);
  await generatePlan(page);

  await fillParty(page, 'Sharma family', [{ age: 72, wheelchair: true }, { age: 45 }, { age: 43 }, { age: 12 }, { age: 9 }]);
  await page.getByRole('button', { name: 'Add late RSVP' }).click();
  await expect(page.getByText('Saved as plan version 2')).toBeVisible();

  const headline = await page.getByTestId('moved-count').textContent();
  const moved = Number(/^(\d+) guests? moved$/.exec(headline ?? '')?.[1]);
  expect(moved).toBeGreaterThan(0);
  const chips = page.locator('.chip[data-moved="true"]');
  await expect(chips).toHaveCount(moved);
  await expect(chips.first()).toHaveCSS('outline-style', 'solid');
  await expect(page.locator('.chip[data-new="true"]')).toHaveCount(5);
  await expect(page.locator('.chip')).toHaveCount(405);

  const moves = page.getByRole('list', { name: 'Moved guests' }).getByRole('listitem');
  await expect(moves).toHaveCount(moved);
  for (const move of await moves.all()) {
    const guest = await move.getAttribute('data-guest');
    const route = (await move.locator('.move-route').textContent()) ?? '';
    const [from, to] = route.split('→').map((t) => t.trim());
    expect(from).not.toBe(to);
    await expect(page.locator(`.table-card[data-table="${to}"] .chip[data-guest="${guest}"][data-moved="true"]`)).toHaveCount(1);
  }
  await expect(page.getByText('No elder or wheelchair user was moved.')).toBeVisible();
  await expect(page.locator('.rule-badge[data-ok="false"]')).toHaveCount(0);
});

test('says why a late party cannot be seated and keeps the plan', async ({ page, request }) => {
  const id = await newEvent(request, 'infeasible');
  await page.goto(`/?event=${id}`);
  await generatePlan(page);

  // 16 more wheelchair users need 32 seats at accessible tables; with the 10 already
  // seated that is 52, and the 5 accessible tables hold 50.
  await fillParty(page, 'Wheelchair group', Array.from({ length: 16 }, () => ({ age: 40, wheelchair: true })));
  await page.getByRole('button', { name: 'Add late RSVP' }).click();

  const alert = page.getByRole('alert');
  await expect(alert).toContainText('Wheelchair group cannot be seated');
  await expect(alert).toContainText('Not enough accessible space');
  await expect(alert).toContainText('Nothing was saved: the previous plan is unchanged.');
  await expect(page.getByRole('heading', { name: /Plan quality/ })).toContainText('version 1');
  await expect(page.locator('.chip')).toHaveCount(400);
  await expect(page.locator('.chip[data-moved="true"], .chip[data-new="true"]')).toHaveCount(0);
});

test('offers the sample guests for an event that does not exist yet', async ({ page }) => {
  const id = `e2e-new-${Date.now().toString(36)}`;
  await page.goto(`/?event=${id}`);
  await expect(page.getByRole('heading', { name: `There is no event called “${id}” yet` })).toBeVisible();
  await page.getByRole('button', { name: 'Load the sample guests' }).click();
  await expect(page.getByRole('list', { name: 'The event in numbers' })).toContainText('400Guests');
  await expect(page.getByRole('button', { name: 'Generate seating plan' })).toBeEnabled();
});
