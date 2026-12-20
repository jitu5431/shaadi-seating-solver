import { describe, expect, it } from 'vitest';
import {
  attemptStats,
  browserTiming,
  describeTiming,
  formatSeconds,
  hallLayout,
  parallelEvidence,
  PARTY_COLORS,
  partyColors,
  ruleChecks,
  seating,
  serverTiming,
  shortName,
  similarColors,
  wheelchairSeats,
} from './plan';
import { eventFixture, execution, solvePlanFixture } from './test/apiExamples';
import type { EventData, Guest } from './types';

function guest(id: string, party: string, age = 40, wheelchair = false): Guest {
  return { id, name: `Guest ${id}`, party_id: party, age, is_elder: age >= 70, uses_wheelchair: wheelchair };
}

describe('wheelchairSeats', () => {
  it('reads the seat-equivalents per wheelchair user from the counts', () => {
    // The documented counts: 400 guests need 410 seats, and the cut-down example lists one wheelchair user.
    const event = eventFixture();
    event.counts = { ...event.counts, guests: 8, seatsNeeded: 9 };
    expect(wheelchairSeats(event)).toBe(2);
    event.counts = { ...event.counts, seatsNeeded: 10 };
    expect(wheelchairSeats(event)).toBe(3);
  });

  it('falls back to 2 when the counts cannot say', () => {
    expect(wheelchairSeats(eventFixture())).toBe(2); // the documented counts are for the whole event
  });
});

describe('hallLayout', () => {
  it('puts each table in its column and row, from the stage to the entrance', () => {
    const hall = hallLayout(eventFixture().tables);
    expect(hall.positioned).toBe(true);
    expect(hall.place.get('T01')).toEqual({ col: 1, row: 1 });
    expect(hall.place.get('T03')).toEqual({ col: 3, row: 1 });
    expect(hall.place.get('T35')).toEqual({ col: 5, row: 5 });
    expect(hall.order.map((t) => t.id)).toEqual(['T01', 'T02', 'T03', 'T07', 'T08', 'T16', 'T17', 'T26', 'T35']);
  });
});

describe('seating', () => {
  it('lists the guests at each table, parties together', () => {
    const byTable = seating(eventFixture(), solvePlanFixture().assignments);
    expect(byTable.get('T26')?.map((g) => g.id)).toEqual(['G002', 'G003']);
    expect(byTable.get('T01')).toEqual([]);
  });
});

describe('partyColors', () => {
  it('gives every member of a party the same colour', () => {
    const colors = partyColors(eventFixture(), solvePlanFixture().assignments);
    expect(colors.get('P002')).toBeDefined();
    expect(PARTY_COLORS).toContain(colors.get('P002'));
  });

  it('gives parties at one table colours that are easy to tell apart', () => {
    const parties = ['P001', 'P002', 'P003', 'P004', 'P005'];
    const event: EventData = {
      ...eventFixture(),
      guests: parties.map((p, i) => guest(`G00${i + 1}`, p)),
    };
    const assignments = Object.fromEntries(event.guests.map((g) => [g.id, 'T01']));
    const colors = parties.map((p) => PARTY_COLORS.indexOf(partyColors(event, assignments).get(p)!));
    for (let i = 0; i < colors.length; i++) {
      for (let j = i + 1; j < colors.length; j++) {
        expect(colors[i]).not.toBe(colors[j]);
        expect(similarColors(colors[i], colors[j])).toBe(false);
      }
    }
  });
});

describe('shortName', () => {
  it('shows the first name, keeping a title or a late guest number', () => {
    expect(shortName('Lata Das')).toBe('Lata');
    expect(shortName('Uncle Rakesh')).toBe('Uncle Rakesh');
    expect(shortName('Sharma family #2')).toBe('Sharma #2');
    expect(shortName('Cher')).toBe('Cher');
  });
});

describe('ruleChecks', () => {
  it('passes every hard rule on the documented plan', () => {
    const checks = ruleChecks(eventFixture(), solvePlanFixture().assignments);
    expect(checks.map((c) => `${c.label}: ${c.ok ? 'OK' : 'broken'}`)).toEqual([
      'Everyone seated: OK',
      'No table over capacity: OK',
      'Wheelchair users at accessible tables: OK',
      'No elders in the draught: OK',
      'Uncles apart: OK',
    ]);
  });

  it('flags each broken rule', () => {
    const plan = solvePlanFixture();
    plan.assignments.G081 = plan.assignments.G375; // the uncles together
    plan.assignments.G001 = 'T35'; // an elder in a wheelchair at a draughty, inaccessible table
    delete plan.assignments.G002; // a guest without a table
    const broken = ruleChecks(eventFixture(), plan.assignments).filter((c) => !c.ok);
    expect(broken.map((c) => c.id)).toEqual(['seated', 'wheelchair', 'draught', 'apart-0']);
    expect(broken[3].detail).toBe('Uncle Rakesh sits at T03 and Uncle Mahesh at T03.');
  });

  it('counts a wheelchair user as two seats', () => {
    const event = eventFixture();
    const plan = solvePlanFixture();
    const nine = Array.from({ length: 9 }, (_, i) => guest(`X${i}`, 'PX'));
    event.guests.push(...nine);
    for (const g of nine) plan.assignments[g.id] = 'T02'; // 9 guests + Lata Das in her wheelchair = 11
    expect(ruleChecks(event, plan.assignments).find((c) => c.id === 'capacity')).toMatchObject({ ok: false, detail: 'Over capacity: T02.' });
  });
});

describe('attemptStats', () => {
  it('gives the best, median and worst penalty of the documented solve', () => {
    expect(attemptStats(execution('solve-done').result!.attempts)).toEqual({
      count: 4,
      failed: 0,
      best: 104,
      median: 104,
      worst: 132,
    });
  });

  it('leaves out attempts that found no plan', () => {
    const attempts = execution('solve-done').result!.attempts;
    attempts[0].score = null;
    attempts[1].score = 120;
    expect(attemptStats(attempts)).toMatchObject({ count: 4, failed: 1, best: 104, median: 120, worst: 132 });
  });
});

describe('timing', () => {
  it('formats seconds to two decimals under 10 s, else one', () => {
    expect(formatSeconds(0.812)).toBe('0.81 s');
    expect(formatSeconds(12.34)).toBe('12.3 s');
  });

  it("reads a run's length from the server's whole-second timestamps, at most a second more", () => {
    const done = execution('solve-done');
    const timing = serverTiming(done.startedAt, done.finishedAt);
    expect(timing).toEqual({ source: 'server', seconds: 1, atMost: 2 });
    expect(describeTiming(timing!)).toBe('about 1 s');
    expect(describeTiming({ source: 'server', seconds: 0, atMost: 1 })).toBe('under 1 s');
    expect(serverTiming(done.startedAt, null)).toBeNull();
    expect(describeTiming(browserTiming(1.862))).toBe('1.86 s');
  });

  it('claims parallel attempts only when their solver times add up to more than the run took', () => {
    const attempts = execution('solve-done').result!.attempts; // 0.941 + 0.951 + 0.944 + 0.95 = 3.786 s
    const proof = parallelEvidence(attempts, browserTiming(1.9));
    expect(proof).toMatchObject({ attempts: 4, runSeconds: 1.9 });
    expect(proof!.solverSeconds).toBeCloseTo(3.786, 6);
    expect(parallelEvidence(attempts, { source: 'server', seconds: 1, atMost: 2 })?.runSeconds).toBe(2);
    expect(parallelEvidence(attempts, browserTiming(4))).toBeNull(); // could have run one after another
    expect(parallelEvidence(attempts.slice(0, 1), browserTiming(0.1))).toBeNull();
    expect(parallelEvidence(attempts, null)).toBeNull();
    const untimed = attempts.map((a) => ({ ...a, metrics: {} }));
    expect(parallelEvidence(untimed, browserTiming(0.1))).toBeNull();
  });
});
