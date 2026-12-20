import { expect, test, type Page } from '@playwright/test';

const tab = (page: Page, name: string) => page.getByRole('navigation').getByRole('button', { name }).click();

async function create(page: Page, preset: string) {
  await page.goto('/');
  await page.getByLabel('Name of the wedding').fill('Asha and Ravi');
  await page.getByText(preset, { exact: true }).click();
  await page.getByRole('button', { name: 'Create venue' }).click();
  await expect(page.getByRole('heading', { name: 'Draw your venue' })).toBeVisible();
}

/** Drag on the plan, in floor units (100 by 60). */
async function drag(page: Page, from: [number, number], to: [number, number]) {
  const box = (await page.locator('svg.canvas').boundingBox())!;
  const at = ([x, y]: [number, number]) => [box.x + (x / 100) * box.width, box.y + (y / 60) * box.height] as const;
  await page.mouse.move(...at(from));
  await page.mouse.down();
  await page.mouse.move(...at(to), { steps: 5 });
  await page.mouse.up();
}

async function paste(page: Page, lines: string) {
  await tab(page, 'Guests');
  await page.getByText('Paste a list').click();
  await page.getByLabel(/One guest per line/).fill(lines);
  await page.getByRole('button', { name: 'Add these guests' }).click();
}

async function ask(page: Page, link: string, name: string, age: string, group = '') {
  await page.goto(link);
  await page.getByLabel('Your name').fill(name);
  await page.getByLabel('Age').fill(age);
  await page.getByLabel(/Who did you come with/).fill(group);
  await page.getByLabel(/WhatsApp number/).fill('9876543210');
  await page.getByRole('button', { name: 'Ask for a seat' }).click();
  await expect(page.getByText(`${name}, you are on the list`)).toBeVisible();
}

test('draw a venue: areas, tables, floors, undo, and it is still there after a reload', async ({ page }) => {
  await create(page, 'Draw my own');
  await page.getByRole('button', { name: 'Eating area' }).click();
  await drag(page, [60, 5], [95, 25]);
  await expect(page.locator('g.food.selected')).toBeVisible();

  await drag(page, [77, 15], [77, 35]); // move it
  await expect(page.locator('g.food')).toHaveAttribute('transform', /^translate\(77\.[45] 3[45](\.\d)?\)$/);
  await page.getByRole('button', { name: 'Undo' }).click();
  await expect(page.locator('g.food')).toHaveAttribute('transform', /^translate\(77\.[45] 1[45](\.\d)?\)$/);

  const width = async () => Number(await page.locator('g.food rect').getAttribute('width'));
  const before = await width();
  await drag(page, [94.8, 24.8], [84.8, 20]); // resize it by the corner
  expect(await width()).toBeLessThan(before - 8);

  await page.getByRole('button', { name: 'Add floor' }).click();
  await page.getByRole('button', { name: 'Table', exact: true }).click();
  await drag(page, [30, 30], [30, 30]);
  await page.getByLabel('Seats').fill('12');
  await page.getByLabel('Shape').selectOption('long');
  await expect(page.locator('.chair')).toHaveCount(12);
  await page.getByRole('button', { name: 'Save venue' }).click();
  await expect(page.getByRole('button', { name: 'Saved' })).toBeVisible();

  await page.reload();
  await expect(page.getByText('2 tables, 20 seats on 2 floors')).toBeVisible();
  await expect(page.locator('g.food')).toBeVisible();
});

test('from sample guests to a full plan', async ({ page }) => {
  await create(page, 'Two floors');
  await tab(page, 'Guests');
  await page.getByRole('button', { name: /sample guests/ }).click();
  await tab(page, 'Seating');
  await page.getByRole('button', { name: 'Arrange everyone' }).click(); // saves the guests first
  await expect(page.getByText('Everyone has a seat.')).toBeVisible();
  await page.getByLabel('Find a guest or group').fill('Kamla Iyer');
  await page.getByRole('button', { name: /Kamla Iyer, Table/ }).click();
  await expect(page.locator('.people', { hasText: 'Suresh Iyer' })).toBeVisible();
  expect(await page.locator('.chair.found').count()).toBeGreaterThan(0);
});

test('a freed seat goes to the first in line, who sees it on their own page', async ({ page, context }) => {
  await create(page, 'Draw my own'); // one table of 8
  await paste(page, Array.from({ length: 8 }, (_, i) => `Guest ${i}, 30, Rao family`).join('\n'));
  await tab(page, 'Seating');
  await page.getByRole('button', { name: 'Arrange everyone' }).click();
  await expect(page.getByText('Everyone has a seat.')).toBeVisible();

  await tab(page, 'Requests');
  const link = await page.getByLabel('Link for guests').inputValue();
  expect(link).not.toContain('session-');
  const younger = await context.newPage();
  const older = await context.newPage();
  await ask(younger, link, 'Young Person', '20', 'Rao');
  await ask(older, link, 'Dadi', '81');

  await page.reload();
  await tab(page, 'Requests');
  await expect(page.locator('ol.queue li')).toHaveText([/Dadi.*Age 81/, /Young Person.*Age 20.*Group is already seated/]);
  await page.getByRole('button', { name: 'Give seat' }).first().click();
  await expect(page.getByRole('alert')).toContainText('There is no free seat for Dadi');

  await tab(page, 'Seating');
  await page.getByRole('button', { name: /Table 1, 8 of 8 seats taken/ }).click();
  await page.getByRole('button', { name: 'Guest 3 is not coming' }).click();
  await page.getByRole('button', { name: 'Yes, free it' }).click();
  await expect(page.getByText("Guest 3's seat is free. Dadi now has Table 1.")).toBeVisible();

  await tab(page, 'Requests');
  const whatsapp = page.getByRole('link', { name: 'WhatsApp' });
  await expect(whatsapp).toHaveAttribute('href', /^https:\/\/wa\.me\/919876543210\?text=Hello%20Dadi/);
  await older.reload();
  await expect(older.getByText('Table 1')).toBeVisible();
});

test('too few seats: elders sit first, the youngest stand, and a freed seat goes to them', async ({ page }) => {
  await create(page, 'Draw my own');
  // 8 seats for 9 guests: Guest 0 (20) is the youngest, Guest 8 (80) an elder.
  await paste(page, Array.from({ length: 9 }, (_, i) => `Guest ${i}, ${20 + 5 * i + (i === 8 ? 20 : 0)}`).join('\n'));
  await expect(page.getByText('Add 1 more seats in Venue.')).toBeVisible();
  await tab(page, 'Seating');
  await page.getByRole('button', { name: 'Arrange everyone' }).click();
  await expect(page.getByText(/1 guest stands for now/)).toBeVisible();
  const standing = page.getByRole('list', { name: 'Standing guests' });
  await expect(standing.getByRole('listitem')).toHaveCount(1);
  await expect(standing).toContainText('Guest 0');
  await expect(page.getByText('8 guests seated, 1 standing')).toBeVisible();
  // Someone does not come: the standing guest takes the seat.
  await page.getByLabel('Find a guest or group').fill('Guest 5');
  await page.getByRole('button', { name: /^Guest 5, / }).click();
  await page.getByRole('button', { name: 'Guest 5 is not coming' }).click();
  await page.getByRole('button', { name: 'Yes, free it' }).click();
  await expect(page.getByText(/Guest 0 now has/)).toBeVisible();
  await expect(page.getByRole('list', { name: 'Standing guests' })).toHaveCount(0);
});

test('fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await create(page, 'One hall');
  for (const name of ['Venue', 'Guests', 'Seating', 'Requests']) {
    await tab(page, name);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  }
});
