// The screenshots in docs/screenshots/frontend, taken from the Path A stack (the SAM CLI's
// local API and DynamoDB Local) with the sample event's synthetic guests. It runs only when
// asked, with sam local up (scripts/local_aws_up.sh, scripts/sam_local_api.sh):
//
//   SCREENSHOTS=1 npx playwright test -c playwright.demo.config.ts screenshots
import { expect, test, type Locator, type Page } from '@playwright/test';
import { fileURLToPath } from 'node:url';
import { DEMO_API_URL as API_URL } from '../playwright.demo.config';

const OUT = fileURLToPath(new URL('../../docs/screenshots/frontend/', import.meta.url));
const EVENT = 'winter-wedding';

test.skip(!process.env.SCREENSHOTS, 'Set SCREENSHOTS=1 to update docs/screenshots/frontend.');
test.setTimeout(120_000);

/** A screenshot of the page from the top of one element to the bottom of another. */
async function shotBetween(page: Page, file: string, top: Locator, bottom: Locator, margin = 16) {
  await page.evaluate(() => window.scrollTo(0, 0));
  const a = (await top.boundingBox())!;
  const b = (await bottom.boundingBox())!;
  const width = page.viewportSize()!.width;
  await page.screenshot({
    path: OUT + file,
    fullPage: true,
    clip: { x: 0, y: Math.max(0, a.y - margin), width, height: b.y + b.height - a.y + 2 * margin },
  });
}

test('screenshots of the dashboard', async ({ page, browser, request }) => {
  expect((await request.post(`${API_URL}/events/${EVENT}/seed`)).status()).toBe(200);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.emulateMedia({ reducedMotion: 'reduce' });

  // 01: the first impression, before any plan.
  await page.goto(`/?event=${EVENT}`);
  await expect(page.getByRole('button', { name: 'Generate seating plan' })).toBeEnabled();
  await page.screenshot({ path: OUT + '01-dashboard.png' });
  await page.getByRole('button', { name: 'Got it' }).click();

  // 02: a generated plan: the run, the hard rules and the quality.
  await page.getByRole('button', { name: 'Generate seating plan' }).click();
  await expect(page.locator('[data-outcome="saved"]')).toBeVisible();
  await shotBetween(page, '02-generated-plan.png', page.locator('.summary'), page.locator('.metrics'));

  // 03: the floor plan, to scale and as table cards.
  await page.locator('.floor').screenshot({ path: OUT + '03-floor-plan.png' });

  // 04: guest search.
  const search = page.getByRole('combobox', { name: 'Find a guest or table' });
  await search.fill('uncle');
  await expect(page.getByRole('option')).toHaveCount(2);
  await shotBetween(page, '04-guest-search.png', page.locator('.floor-head'), page.locator('.table-card').nth(13));
  await page.getByRole('option').first().click();
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  // 05: a family highlighted across the hall, with its explanation.
  const chip = page.locator('.table-card[data-zone="warm"] .chip[data-elder="true"]').first();
  await chip.locator('.chip-button').click();
  await expect(page.getByRole('region', { name: 'Selection' })).toBeVisible();
  await chip.evaluate((el) => el.closest('.table-card')!.scrollIntoView({ block: 'start' }));
  await page.evaluate(() => window.scrollBy(0, -140));
  await page.screenshot({ path: OUT + '05-family-highlight.png' });
  await page.keyboard.press('Escape');

  // 06, 07: the late RSVP and what it preserved.
  await page.getByRole('button', { name: 'Use an example' }).click();
  await page.getByRole('button', { name: 'Add late RSVP' }).click();
  await expect(page.getByTestId('comparison')).toBeVisible();
  await page.locator('.rsvp-area').screenshot({ path: OUT + '06-late-rsvp.png' });
  await page.getByTestId('comparison').screenshot({ path: OUT + '07-seating-preservation.png' });

  // 08: before and after, the affected tables only.
  await page.getByRole('button', { name: 'Show the affected tables on the floor plan' }).click();
  await expect(page.getByRole('checkbox', { name: /Show affected tables only/ })).toBeChecked();
  await page.locator('.floor').screenshot({ path: OUT + '08-before-after.png' });

  // 10: the same page on a phone, at the late RSVP's result.
  const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, reducedMotion: 'reduce' });
  await phone.goto(`/?event=${EVENT}`);
  await expect(phone.getByTestId('comparison')).toBeVisible();
  await phone.getByRole('button', { name: 'Got it' }).click();
  await phone.locator('#comparison-title').evaluate((el) => el.scrollIntoView({ block: 'start' }));
  await phone.evaluate(() => window.scrollBy(0, -12));
  await phone.screenshot({ path: OUT + '10-mobile-view.png' });
  await phone.close();

  // 09: a late party that cannot be seated (the prepared example: 16 more wheelchair users),
  // the reason, and the plan kept.
  await page.getByRole('button', { name: 'Try an impossible request' }).click();
  await page.getByRole('button', { name: 'Add late RSVP' }).click();
  const failed = page.locator('[data-outcome="failed"]');
  await expect(failed).toBeVisible();
  await failed.evaluate((el) => el.closest('.run')!.scrollIntoView({ block: 'start' }));
  await page.evaluate(() => window.scrollBy(0, -16));
  await page.mouse.move(0, 0); // not left hovering over a form field
  await page.screenshot({ path: OUT + '09-infeasible-request.png' });
});
