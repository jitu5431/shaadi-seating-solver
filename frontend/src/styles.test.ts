// Colour contrast of the design tokens in styles.css, by the WCAG 2.2 formula: text needs
// 4.5:1, and the parts of a graphic 3:1 against what they sit on.
//
// A regression: the "moved" part of the late RSVP's stayed/moved bar was 2.78:1 against the
// panel, too faint to see. It is now #c27716.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

// Read from disk: the tests run with css: false, which empties every CSS import, ?raw included.
const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), 'styles.css'), 'utf8');

const start = css.indexOf(':root {');
const root = css.slice(start, css.indexOf('}', start));
const tokens: Record<string, string> = Object.fromEntries(
  [...root.matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\b/gi)].map((m) => [m[1], m[2]]),
);

function luminance(hex: string): number {
  const channel = (shift: number) => {
    const c = ((parseInt(hex.slice(1), 16) >> shift) & 255) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(16) + 0.7152 * channel(8) + 0.0722 * channel(0);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

describe('colour tokens', () => {
  it('are read from styles.css', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
    expect(tokens).toMatchObject({ surface: '#ffffff', moved: expect.stringMatching(/^#/), stayed: expect.stringMatching(/^#/) });
  });

  it('give text at least 4.5:1 on panels and on the page', () => {
    for (const text of ['ink', 'ink-2', 'maroon', 'good', 'warn', 'bad', 'focus']) {
      for (const background of ['surface', 'page']) {
        expect(contrast(tokens[text], tokens[background]), `${text} on ${background}`).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it('give the stayed and moved parts of the preservation bar at least 3:1 on the panel', () => {
    expect(contrast(tokens.moved, tokens.surface)).toBeGreaterThanOrEqual(3);
    expect(contrast(tokens.stayed, tokens.surface)).toBeGreaterThanOrEqual(3);
  });
});
