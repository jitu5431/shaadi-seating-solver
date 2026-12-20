// The page recognises the original sample by fingerprint, and draws the sample hall's
// landmarks from venues.ts. These tests tie both to the real files: data/sample_event.json,
// the generator that made it, and the backend test that pins the same fingerprint.
import { createHash } from 'node:crypto';
import { describe, expect, it } from 'vitest';
import backendSampleTest from '../../backend/tests/test_sample_data.py?raw';
import sampleText from '../../data/sample_event.json?raw';
import generator from '../../scripts/generate_sample_event.py?raw';
import { defaultPenalties, isOriginalSample, SAMPLE_BENCHMARK, scoredWithDefaults } from './benchmark';
import { warmDemand } from './explain';
import { canonicalJson, sha256Hex } from './fingerprint';
import { solvePlanFixture } from './test/apiExamples';
import type { EventData, Guest, Plan, Rule, Table } from './types';
import { SAMPLE_HALL, venueFor } from './venues';

const sample = JSON.parse(sampleText) as { guests: Guest[]; tables: Table[]; rules: Rule[] };
const sampleEvent: EventData = {
  eventId: 'demo',
  counts: { guests: 400, parties: 110, tables: 46, rules: 1, seatsNeeded: 410, seats: 460 },
  ...sample,
};

/** A Python tuple of points, e.g. "((45.0, 72.0), (4.0, 6.0))", as {x, y} points. */
function points(text: string): { x: number; y: number }[] {
  return [...text.matchAll(/\(\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*\)/g)].map((m) => ({ x: Number(m[1]), y: Number(m[2]) }));
}

function constant(name: string): string {
  const match = new RegExp(`^${name} = (.+)$`, 'm').exec(generator);
  if (!match) throw new Error(`${name} is not in the generator`);
  return match[1];
}

describe('fingerprints', () => {
  it('hashes like SHA-256 everywhere', () => {
    for (const text of ['', 'abc', 'a'.repeat(55), 'a'.repeat(56), 'a'.repeat(64), 'naïve ✓', 'x'.repeat(5000)]) {
      expect(sha256Hex(text)).toBe(createHash('sha256').update(text, 'utf8').digest('hex'));
    }
  });

  it("writes JSON as Python's json.dumps(sort_keys=True, separators=(',', ':')) does", () => {
    expect(canonicalJson({ b: [1, true, null], a: 'é' })).toBe('{"a":"\\u00e9","b":[1,true,null]}');
  });

  it('escapes DEL and every character above it, as Python does', () => {
    // A regression: DEL (U+007F) stayed raw, but Python's ensure_ascii escapes it. Expected value from
    // python3 -c 'import json; print(json.dumps({"a": "\x7f\x80é😀"}, sort_keys=True, separators=(",", ":")))'
    expect(canonicalJson({ a: '\u007f\u0080é😀', b: '~ tab\t' })).toBe('{"a":"\\u007f\\u0080\\u00e9\\ud83d\\ude00","b":"~ tab\\t"}');
  });

  it('recognises the original sample, and the backend pins the same fingerprint', () => {
    expect(sha256Hex(canonicalJson({ guests: sample.guests, rules: sample.rules }))).toBe(SAMPLE_BENCHMARK.guestsAndRulesSha256);
    expect(backendSampleTest).toContain(SAMPLE_BENCHMARK.guestsAndRulesSha256);
    expect(isOriginalSample(sampleEvent)).toBe(true);
    const older = { ...sampleEvent, guests: sampleEvent.guests.map((g, i) => (i === 0 ? { ...g, age: g.age + 1 } : g)) };
    expect(isOriginalSample(older)).toBe(false);
  });
});

describe('the sample hall', () => {
  it('is recognised by its tables, and no other hall is', () => {
    expect(venueFor(sample.tables)).toBe(SAMPLE_HALL);
    const moved = sample.tables.map((t, i) => (i === 0 ? { ...t, x: t.x + 1 } : t));
    expect(venueFor(moved)).toBeNull();
  });

  it('matches the generator: entrance, walls, dance floor and step-free route', () => {
    const [entrance] = points(constant('MAIN_ENTRANCE'));
    expect(SAMPLE_HALL.entrance).toEqual(entrance);
    // "the main entrance ... is in the middle of the bottom wall"
    expect(generator).toContain('the main entrance (level, with a\n# ramp) is in the middle of the bottom wall');
    expect(SAMPLE_HALL.walls).toEqual({ width: 2 * entrance.x, depth: entrance.y });
    expect(SAMPLE_HALL.danceFloor).toEqual(points(constant('DANCE_FLOOR')));
    const route = constant('STEP_FREE_ROUTE');
    expect(route.startsWith('(MAIN_ENTRANCE,')).toBe(true);
    expect(SAMPLE_HALL.stepFreeRoute).toEqual([entrance, ...points(route)]);
    expect(SAMPLE_HALL.stepFreeReach).toBe(Number(constant('STEP_FREE_REACH')));
    expect(SAMPLE_HALL.stepFreeRouteDescription).toContain(`within ${SAMPLE_HALL.stepFreeReach} m`);
  });

  it("describes the zones as the generator places them", () => {
    expect(generator).toMatch(/WARM_ROW = \d+ {2}# front row, by the stage heaters/);
    expect(generator).toMatch(/DRAUGHTY = .*# 8 tables nearest the entrance/);
    expect(SAMPLE_HALL.zoneNotes).toEqual({ warm: 'In the front row, by the stage heaters.', draughty: 'Nearest the main entrance.' });
  });

  it("has the warm-seat shortage CLAUDE.md describes: elders' families need 69 seats, warm tables hold 60", () => {
    expect(warmDemand(sampleEvent, 2)).toEqual({ need: 69, warmSeats: 60 });
  });
});

describe('the benchmark', () => {
  // Three guests at two tables: an elder of 76 (priority 2) at a normal table, and a party
  // of two split across both tables.
  const event: EventData = {
    eventId: 'tiny',
    counts: { guests: 3, parties: 2, tables: 2, rules: 0, seatsNeeded: 3, seats: 20 },
    guests: [
      { id: 'G1', name: 'A', party_id: 'P1', age: 76, is_elder: true, uses_wheelchair: false },
      { id: 'G2', name: 'B', party_id: 'P2', age: 30, is_elder: false, uses_wheelchair: false },
      { id: 'G3', name: 'C', party_id: 'P2', age: 30, is_elder: false, uses_wheelchair: false },
    ],
    tables: [
      { id: 'T1', capacity: 10, zone: 'normal', accessible: false, x: 0, y: 0 },
      { id: 'T2', capacity: 10, zone: 'warm', accessible: false, x: 10, y: 0 },
    ],
    rules: [],
  };
  const assignments = { G1: 'T1', G2: 'T1', G3: 'T2' }; // loads 2 and 1: the most even split
  const scored = (metrics: Partial<Plan['metrics']>): Plan => ({
    ...solvePlanFixture(),
    assignments,
    metrics: { ...solvePlanFixture().metrics, ...metrics },
  });

  it('recomputes the penalties with the default weights', () => {
    expect(defaultPenalties(event, scored({}))).toEqual({ warmth: 80, split: 60, balance: 0 });
  });

  it('applies only when the plan was scored with the default weights', () => {
    expect(scoredWithDefaults(event, scored({ elder_warmth_penalty: 80, party_split_penalty: 60, seat_imbalance_penalty: 0 }))).toBe(true);
    expect(scoredWithDefaults(event, scored({ elder_warmth_penalty: 40, party_split_penalty: 60, seat_imbalance_penalty: 0 }))).toBe(false);
    // the documented plan's metrics are for all 400 guests, not the 8 the fixture lists
    expect(scoredWithDefaults(event, solvePlanFixture())).toBe(false);
  });
});
