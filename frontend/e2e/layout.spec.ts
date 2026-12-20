// Layout regressions, in a real browser: what the component tests cannot see because they
// do not apply the stylesheet. Against the real local API, like the other end-to-end tests.
import { expect, test, type Page } from '@playwright/test';
import { API_URL } from '../playwright.config';

// The sizes the page was reviewed at: desktop, laptop, small laptop, tablet and phone.
const SIZES = [
  { width: 1440, height: 900 },
  { width: 1366, height: 768 },
  { width: 1280, height: 800 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
];

async function plan(page: Page, { lateRsvp }: { lateRsvp: boolean }) {
  const id = `e2e-layout-${Date.now().toString(36)}`;
  expect((await page.request.post(`${API_URL}/events/${id}/seed`)).status()).toBe(200);
  await page.goto(`/?event=${id}`);
  await page.getByRole('button', { name: 'Generate seating plan' }).click();
  await expect(page.locator('[data-outcome="saved"]')).toContainText('Saved as plan version 1.');
  if (!lateRsvp) return;
  await page.getByRole('button', { name: 'Use an example' }).click();
  await page.getByRole('button', { name: 'Add late RSVP' }).click();
  await expect(page.getByTestId('comparison')).toBeVisible();
}

test('no page size scrolls sideways, with a plan and a late RSVP on screen', async ({ page }) => {
  await plan(page, { lateRsvp: true });
  for (const size of SIZES) {
    await page.setViewportSize(size);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(overflow, `${size.width}x${size.height} scrolls sideways by ${overflow}px`).toBeLessThanOrEqual(0);
  }
});

test('the seating quality tiles fill their row on a wide screen', async ({ page }) => {
  // A regression: the grid left an empty column at 1440 px, squeezing "400 of 400" onto two lines.
  await page.setViewportSize({ width: 1440, height: 900 });
  await plan(page, { lateRsvp: false });
  const boxes = await page.locator('.metrics > .tiles:not(.tiles-repair)').evaluate((grid) => {
    const outer = grid.getBoundingClientRect();
    const tiles = [...grid.children].map((tile) => tile.getBoundingClientRect());
    return { right: outer.right, tops: tiles.map((t) => Math.round(t.top)), lastRight: tiles[tiles.length - 1].right };
  });
  expect(new Set(boxes.tops).size).toBe(1); // one row
  expect(Math.abs(boxes.right - boxes.lastRight)).toBeLessThanOrEqual(1);
  const seated = page.getByRole('group', { name: 'Guests seated', exact: true }).locator('.tile-number');
  await expect(seated).toHaveText('400 of 400');
  const { height, fontSize } = await seated.evaluate((el) => ({
    height: el.getBoundingClientRect().height,
    fontSize: parseFloat(getComputedStyle(el).fontSize),
  }));
  expect(height).toBeLessThan(fontSize * 2); // one line, not two
});

test('the hall map key shows the accessible-table ring', async ({ page }) => {
  // A regression: the key's border used a colour variable that was not defined there, so the
  // whole border was dropped and the "Accessible" swatch was invisible.
  await plan(page, { lateRsvp: false });
  const swatch = page.locator('.map-key-accessible');
  await expect(swatch).toBeVisible();
  const border = await swatch.evaluate((el) => {
    const style = getComputedStyle(el);
    return { style: style.borderTopStyle, width: parseFloat(style.borderTopWidth), colour: style.borderTopColor };
  });
  expect(border.style).toBe('solid');
  expect(border.width).toBeGreaterThanOrEqual(2);
  expect(border.colour).not.toBe('rgba(0, 0, 0, 0)');
});

test('the late RSVP form keeps each guest on one line, with Remove at the end', async ({ page }) => {
  // A regression: the age box was too wide for the form's column, which pushed Remove out of line.
  await page.setViewportSize({ width: 1440, height: 900 });
  await plan(page, { lateRsvp: false });
  await page.getByRole('button', { name: 'Add a guest' }).click();
  const rows = await page.locator('.guest-row').evaluateAll((items) =>
    items.map((row) => {
      const box = row.getBoundingClientRect();
      const contentRight = box.right - parseFloat(getComputedStyle(row).paddingRight);
      const centres = [...row.children].map((child) => {
        const b = child.getBoundingClientRect();
        return b.top + b.height / 2;
      });
      return { gap: contentRight - row.querySelector('button.quiet')!.getBoundingClientRect().right, spread: Math.max(...centres) - Math.min(...centres) };
    }),
  );
  expect(rows).toHaveLength(2);
  for (const row of rows) {
    expect(Math.abs(row.gap)).toBeLessThanOrEqual(1); // Remove ends the row
    expect(row.spread).toBeLessThanOrEqual(8); // number, age, wheelchair and Remove on one line
  }
});
