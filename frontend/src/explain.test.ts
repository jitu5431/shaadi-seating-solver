import { describe, expect, it } from 'vitest';
import sampleText from '../../data/sample_event.json?raw';
import { buildComparison } from './comparison';
import { explainGuest, explainRule, explainTable, rsvpReasons, type ExplainContext } from './explain';
import { eventAfterRsvpFixture, eventFixture, rsvpPlanFixture, solvePlanFixture } from './test/apiExamples';
import type { EventData, Guest } from './types';
import { SAMPLE_HALL } from './venues';

function context(extra: Partial<ExplainContext> = {}): ExplainContext {
  return { event: eventFixture(), seating: solvePlanFixture().assignments, perWheelchair: 2, venue: null, comparison: null, ...extra };
}

describe('explainRule', () => {
  it('finds the two uncles at their actual tables', () => {
    const uncles = explainRule(context(), 'apart-0')!;
    expect(uncles.title).toBe('Uncle Rakesh and Uncle Mahesh');
    expect(uncles.lines).toEqual(['Uncle Rakesh (T03) and Uncle Mahesh (T08) sit at different tables because of an explicit seating rule.']);
    expect([...uncles.guests]).toEqual(['G375', 'G081']);
    expect([...uncles.tables]).toEqual(['T03', 'T08']);
  });

  it('points out the elders and the wheelchair users with their tables', () => {
    const elders = explainRule(context(), 'draught')!;
    expect(elders.lines).toEqual(['1 elder (70 or older): 1 at warm tables, 0 at normal tables, 0 at draughty tables.']);
    expect([...elders.guests]).toEqual(['G001']);
    const wheelchairs = explainRule(context({ venue: SAMPLE_HALL }), 'wheelchair')!;
    expect(wheelchairs.lines[0]).toBe('1 of 1 wheelchair user sit at accessible tables: T01, T02 and T07.');
    expect(wheelchairs.lines[1]).toBe(SAMPLE_HALL.stepFreeRouteDescription);
    expect([...wheelchairs.tables]).toEqual(['T01', 'T02', 'T07']);
  });
});

describe('explainTable', () => {
  it('says what the zone means, and adds where it is only for a known hall', () => {
    expect(explainTable(context(), 'T35')!.lines[0]).toBe('Draughty zone. No elder is ever seated here: a hard rule.');
    expect(explainTable(context({ venue: SAMPLE_HALL }), 'T35')!.lines[0]).toBe(
      'Draughty zone. Nearest the main entrance. No elder is ever seated here: a hard rule.',
    );
  });

  it('claims step-free access only where the venue says so', () => {
    expect(explainTable(context(), 'T07')!.lines).toContain('This table is marked accessible: wheelchair users can sit here.');
    expect(explainTable(context({ venue: SAMPLE_HALL }), 'T07')!.lines).toContain(
      'This table has step-free access: it is within 6.5 m of the step-free route from the main entrance.',
    );
    expect(explainTable(context(), 'T02')!.lines).toContain('2 of 10 seat-equivalents taken by 1 guest (a wheelchair user takes 2).');
  });

  it('lists what a late RSVP changed at the table', () => {
    const event = eventAfterRsvpFixture();
    const comparison = buildComparison(event, rsvpPlanFixture(), solvePlanFixture().assignments);
    const t16 = explainTable(context({ event, seating: rsvpPlanFixture().assignments, comparison }), 'T16')!;
    expect(t16.lines).toContain('Late RSVP: 2 guests moved out and 3 new guests seated.');
  });
});

describe('explainGuest', () => {
  it('explains an elder in a wheelchair at a warm, accessible table', () => {
    const lata = explainGuest(context({ venue: SAMPLE_HALL }), 'G001')!;
    expect(lata.lines).toEqual([
      'Age 85 · party P001 · table T02, warm zone, accessible.',
      'As an elder, this guest sits at a warm table, away from the draught.',
      'Uses a wheelchair: takes 2 seat-equivalents and sits at an accessible table, a hard rule. T02 is within 6.5 m of the step-free route.',
    ]);
  });

  it('names the explicit rule that keeps an uncle apart', () => {
    const rakesh = explainGuest(context(), 'G375')!;
    expect(rakesh.lines).toContain('Seated apart from Uncle Mahesh (at T08) because of an explicit seating rule.');
    expect([...rakesh.tables]).toEqual(['T03', 'T08']);
  });

  it("states the warm-seat shortage for an elder at a normal table, from the sample's data", () => {
    const sample = JSON.parse(sampleText) as EventData;
    const elder = sample.guests.find((g) => g.is_elder)!;
    const lines = explainGuest({ ...context(), event: sample, seating: { [elder.id]: 'T07' } }, elder.id)!.lines;
    expect(lines).toContain('As an elder, this guest sits at a normal table: elders never sit at draughty tables.');
    expect(lines).toContain("Not every elder can sit warm: elders' families need 69 seat-equivalents, and the warm tables hold 60.");
  });

  it('says who moved, where, and for whom', () => {
    const event = eventAfterRsvpFixture();
    const comparison = buildComparison(event, rsvpPlanFixture(), solvePlanFixture().assignments);
    const ctx = context({ event, seating: rsvpPlanFixture().assignments, comparison });
    expect(explainGuest(ctx, 'G200')!.lines).toContain(
      'Moved from T16 to T35 to make room for the late RSVP “Sharma family”, together with their whole party (2 guests).',
    );
    expect(explainGuest(ctx, 'G199')!.lines).toContain('Moved from T07 to T17 to make room for the late RSVP “Sharma family”.');
    expect(explainGuest(ctx, 'G401')!.lines).toContain('Late RSVP guest, seated by the repair: keeping the party together (2 close tables).');
  });
});

describe('rsvpReasons', () => {
  function filler(id: string): Guest {
    return { id, name: id, party_id: `P-${id}`, age: 30, is_elder: false, uses_wheelchair: false };
  }

  it('says why the family could not simply sit down, when no accessible table had room', () => {
    const event = eventAfterRsvpFixture();
    const before = { ...solvePlanFixture().assignments };
    const after = { ...rsvpPlanFixture().assignments };
    // Fill the accessible tables: T01 to 9 of 10, T02 to 9 (with Lata's 2), T07 to 8 (with Meera).
    const fill = (table: string, n: number) => {
      for (let i = 0; i < n; i++) {
        const g = filler(`F-${table}-${i}`);
        event.guests.push(g);
        before[g.id] = table;
        after[g.id] = table;
      }
    };
    fill('T01', 9);
    fill('T02', 7);
    fill('T07', 7);
    const comparison = buildComparison(event, { ...rsvpPlanFixture(), assignments: after }, before);
    expect(rsvpReasons(event, comparison, 2)).toEqual([
      'The family needs 6 seat-equivalents, with a wheelchair user at an accessible table. Before the RSVP, no accessible table had that much room: the most free was 2 at T07.',
    ]);
  });

  it('gives no reason the data does not show', () => {
    const event = eventAfterRsvpFixture();
    const comparison = buildComparison(event, rsvpPlanFixture(), solvePlanFixture().assignments);
    expect(rsvpReasons(event, comparison, 2)).toEqual([]); // T01 was empty before: room enough
  });
});
