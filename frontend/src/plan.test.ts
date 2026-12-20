import { describe, expect, it } from 'vitest';
import {
  attemptStats,
  hallLayout,
  lateChange,
  PARTY_COLORS,
  partyColors,
  ruleChecks,
  seating,
  shortName,
  similarColors,
  wheelchairSeats,
} from './plan';
import { eventAfterRsvpFixture, eventFixture, execution, rsvpPlanFixture, solvePlanFixture } from './test/apiExamples';
import type { EventData, Guest, Plan } from './types';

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
    const byTable = seating(eventFixture(), solvePlanFixture());
    expect(byTable.get('T26')?.map((g) => g.id)).toEqual(['G002', 'G003']);
    expect(byTable.get('T01')).toEqual([]);
  });
});

describe('partyColors', () => {
  it('gives every member of a party the same colour', () => {
    const colors = partyColors(eventFixture(), solvePlanFixture());
    expect(colors.get('P002')).toBeDefined();
    expect(PARTY_COLORS).toContain(colors.get('P002'));
  });

  it('gives parties at one table colours that are easy to tell apart', () => {
    const parties = ['P001', 'P002', 'P003', 'P004', 'P005'];
    const event: EventData = {
      ...eventFixture(),
      guests: parties.map((p, i) => guest(`G00${i + 1}`, p)),
    };
    const plan = { ...solvePlanFixture(), assignments: Object.fromEntries(event.guests.map((g) => [g.id, 'T01'])) };
    const colors = parties.map((p) => PARTY_COLORS.indexOf(partyColors(event, plan as Plan).get(p)!));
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
    const checks = ruleChecks(eventFixture(), solvePlanFixture());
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
    const broken = ruleChecks(eventFixture(), plan).filter((c) => !c.ok);
    expect(broken.map((c) => c.id)).toEqual(['seated', 'wheelchair', 'draught', 'apart-0']);
    expect(broken[3].detail).toBe('Uncle Rakesh sits at T03 and Uncle Mahesh at T03.');
  });

  it('counts a wheelchair user as two seats', () => {
    const event = eventFixture();
    const plan = solvePlanFixture();
    const nine = Array.from({ length: 9 }, (_, i) => guest(`X${i}`, 'PX'));
    event.guests.push(...nine);
    for (const g of nine) plan.assignments[g.id] = 'T02'; // 9 guests + Lata Das in her wheelchair = 11
    expect(ruleChecks(event, plan).find((c) => c.id === 'capacity')).toMatchObject({ ok: false, detail: 'Over capacity: T02.' });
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

describe('lateChange', () => {
  it("names the late RSVP's moves", () => {
    const change = lateChange(eventAfterRsvpFixture(), rsvpPlanFixture());
    expect(change).toMatchObject({ partyName: 'Sharma family', tables: ['T07', 'T16'], added: 5, movedCount: 3, protectedMoved: 0 });
    expect(change?.moved).toEqual([
      { guest: 'G199', from_table: 'T07', to_table: 'T17', name: 'Meera Dubey' },
      { guest: 'G200', from_table: 'T16', to_table: 'T35', name: 'Isha Chauhan' },
      { guest: 'G201', from_table: 'T16', to_table: 'T35', name: 'Anil Chauhan' },
    ]);
  });

  it('is null for a plan from a solve', () => {
    expect(lateChange(eventFixture(), solvePlanFixture())).toBeNull();
  });
});
