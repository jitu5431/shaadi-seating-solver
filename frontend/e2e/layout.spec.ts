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
const DESKTOP = SIZES.slice(0, 3);

// The layout must not fit only macOS's system font. Linux's default sans-serif, DejaVu Sans, is
// much wider, and CI found two layouts that broke with it. Verdana (macOS and Windows) is a
// little wider still; where it is missing, as on Linux, DejaVu Sans is used.
const FONTS = [
  { name: "the page's own font", css: '' },
  { name: 'a wide font', css: "body, body * { font-family: Verdana, 'DejaVu Sans', sans-serif !important; }" },
];

/** Runs check at each size, in each font: the page's own first, then the wide one. */
async function inEachFont(page: Page, sizes: { width: number; height: number }[], check: (where: string) => Promise<void>) {
  for (const font of FONTS) {
    if (font.css) {
      await page.addStyleTag({ content: font.css });
      await page.evaluate(() => document.fonts.ready);
    }
    for (const size of sizes) {
      await page.setViewportSize(size);
      await check(`${size.width} px wide, in ${font.name}`);
    }
  }
}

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

test('the seating quality tiles fill one row, each value on one line, in any font', async ({ page }) => {
  // Regressions: the grid left an empty column at 1440 px, squeezing "400 of 400" onto two lines.
  // Then CI found it on two lines again in Linux's wider font, and on macOS it was on two lines
  // at 1366 and 1280 px.
  await plan(page, { lateRsvp: false });
  await expect(page.getByRole('group', { name: 'Guests seated', exact: true }).locator('.tile-number')).toHaveText('400 of 400');
  await inEachFont(page, DESKTOP, async (where) => {
    const grid = await page.locator('.metrics > .tiles:not(.tiles-repair)').evaluate((grid) => ({
      right: grid.getBoundingClientRect().right,
      tiles: [...grid.children].map((tile) => {
        const value = tile.querySelector('.tile-number')!;
        return {
          top: Math.round(tile.getBoundingClientRect().top),
          right: tile.getBoundingClientRect().right,
          value: value.textContent,
          lines: value.getBoundingClientRect().height / parseFloat(getComputedStyle(value).fontSize),
        };
      }),
    }));
    expect(new Set(grid.tiles.map((t) => t.top)).size, `one row, ${where}`).toBe(1);
    expect(Math.abs(grid.right - grid.tiles[grid.tiles.length - 1].right), `no empty column, ${where}`).toBeLessThanOrEqual(1);
    for (const tile of grid.tiles) expect(tile.lines, `"${tile.value}" on one line, ${where}`).toBeLessThan(2);
  });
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

test('the hall map labels the changed tables over a halo, so no ring crosses a label', async ({ page }) => {
  // A regression: after the Sharma family's RSVP, the label of T07, between two rows of tables,
  // was crossed by the thick ring of accessible table T01 above it.
  await plan(page, { lateRsvp: true });
  await page.getByRole('button', { name: 'Show the affected tables on the floor plan' }).click();
  const labels = page.locator('.hall-map .map-id');
  await expect(labels).not.toHaveCount(0);
  const floor = await page.locator('.hall-map .map-walls').evaluate((el) => getComputedStyle(el).fill);
  for (const label of await labels.all()) {
    const style = await label.evaluate((el) => {
      const cs = getComputedStyle(el);
      return { text: el.textContent, order: cs.paintOrder, stroke: cs.stroke, width: parseFloat(cs.strokeWidth) };
    });
    expect(style.order, `${style.text} draws its halo first`).toMatch(/^stroke/);
    expect(style.stroke, `${style.text}'s halo is the floor's colour`).toBe(floor);
    expect(style.width, `${style.text} has a halo`).toBeGreaterThan(0);
  }
});

test('the late RSVP form keeps each guest on one line, with Remove at the end, in any font', async ({ page }) => {
  // Regressions: the age box was too wide for the form's column, which pushed Remove out of line.
  // Then CI found Remove on a line of its own in Linux's wider font: the row had fitted with 2 px
  // to spare.
  await plan(page, { lateRsvp: false });
  await page.getByRole('button', { name: 'Add a guest' }).click();
  await inEachFont(page, DESKTOP, async (where) => {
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
      expect(Math.abs(row.gap), `Remove ends the row, ${where}`).toBeLessThanOrEqual(1);
      expect(row.spread, `number, age, wheelchair and Remove on one line, ${where}`).toBeLessThanOrEqual(8);
    }
  });
});
