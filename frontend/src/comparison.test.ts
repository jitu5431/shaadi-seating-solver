import { describe, expect, it } from 'vitest';
import { buildComparison, comparePlans, formatShare, previousSeating, summarize, type Seating } from './comparison';
import { eventAfterRsvpFixture, response, rsvpPlanFixture, solvePlanFixture } from './test/apiExamples';
import { lateRsvp, syntheticRsvpPlan as plan } from './test/synthetic';
import type { DiffResponse } from './types';

describe('comparePlans', () => {
  it('finds the documented diff between plan versions 1 and 2', () => {
    const before = solvePlanFixture().assignments;
    const after = rsvpPlanFixture().assignments;
    const documented = response<DiffResponse>('diff').diff;
    expect(comparePlans(before, after)).toEqual(documented);
  });

  it('rebuilds the plan before from the plan after and the diff API', () => {
    const after = rsvpPlanFixture().assignments;
    expect(previousSeating(after, response<DiffResponse>('diff').diff)).toEqual(solvePlanFixture().assignments);
  });
});

describe('buildComparison', () => {
  it('computes the preservation from the two plans: 397 of 400 kept their tables', () => {
    const { event, before, after } = lateRsvp();
    const c = buildComparison(event, plan(after), before);
    expect(c).toMatchObject({
      originalGuests: 400,
      updatedGuests: 405,
      stillAttending: 400,
      unchanged: 397,
      removed: 0,
      eldersMoved: 0,
      wheelchairUsersMoved: 0,
      protectedMoved: 0,
      previousVersion: 1,
      currentVersion: 2,
    });
    expect(c.added.map((a) => a.guest)).toEqual(['G401', 'G402', 'G403', 'G404', 'G405']);
    expect(c.moved.map((m) => [m.guest, m.from, m.to])).toEqual([
      ['G011', 'T02', 'T43'],
      ['G012', 'T02', 'T43'],
      ['G021', 'T03', 'T44'],
    ]);
    expect(c.preservedPct).toBe(99.25);
    expect(formatShare(c.unchanged, c.stillAttending)).toBe('99.25%');
    expect(c.partyTables).toEqual([
      { table: 'T41', guests: 2 },
      { table: 'T42', guests: 3 },
    ]);
    expect(c.tables.get('T02')).toEqual({ movedOut: 2, movedIn: 0, added: 0 });
    expect(c.tables.get('T43')).toEqual({ movedOut: 0, movedIn: 2, added: 0 });
    expect(c.tables.get('T41')).toEqual({ movedOut: 0, movedIn: 0, added: 2 });
  });

  it('says 100% and that nobody moved when nobody did', () => {
    const { event, before } = lateRsvp();
    const after: Seating = { ...before, G401: 'T41', G402: 'T41', G403: 'T41', G404: 'T41', G405: 'T41' };
    const c = buildComparison(event, plan(after, { metrics: { ...rsvpPlanFixture().metrics, together_rank: 0 } }), before);
    expect(c.moved).toHaveLength(0);
    expect(formatShare(c.unchanged, c.stillAttending)).toBe('100%');
    const s = summarize(c);
    expect(s.headline).toBe('5 new guests accommodated while 100% of existing guests kept their original tables.');
    expect(s.statements.map((t) => t.text)).toContain('No existing guest had to move.');
    expect(s.placement).toBe('Sharma family: all 5 guests sit together at T41.');
  });

  it('leaves guests no longer in the plan out of the share', () => {
    const { event, before, after } = lateRsvp();
    delete after.G100; // cancelled
    const c = buildComparison(event, plan(after), before);
    expect(c).toMatchObject({ originalGuests: 400, stillAttending: 399, removed: 1, unchanged: 396 });
    expect(formatShare(c.unchanged, c.stillAttending)).toBe('99.24%'); // 396 / 399 = 99.248..., rounded down
  });

  it('has no share when nobody was seated before', () => {
    const { event } = lateRsvp();
    const c = buildComparison(event, plan({ G401: 'T41' }), {});
    expect(c.preservedPct).toBeNull();
    expect(formatShare(c.unchanged, c.stillAttending)).toBe('n/a');
    expect(summarize(c).headline).toBe('1 new guest accommodated. No guests were seated before.');
  });

  it('counts each protected guest once, even an elder in a wheelchair', () => {
    const { event, before, after } = lateRsvp();
    event.guests[8] = { ...event.guests[8], uses_wheelchair: true }; // G009: 75 and in a wheelchair
    after.G009 = 'T45';
    after.G010 = 'T45'; // a wheelchair user
    const c = buildComparison(event, plan(after), before);
    expect(c).toMatchObject({ eldersMoved: 1, wheelchairUsersMoved: 2, protectedMoved: 2 });
    const s = summarize(c);
    expect(s.statements.find((t) => t.tone === 'bad')?.text).toBe(
      '2 elderly or wheelchair-using guests had to move (1 elder, 2 wheelchair users).',
    );
  });
});

describe('formatShare', () => {
  it('rounds down, so it never shows 100% while someone moved', () => {
    expect(formatShare(397, 400)).toBe('99.25%');
    expect(formatShare(3999, 4000)).toBe('99.97%');
    expect(formatShare(399999, 400000)).toBe('99.99%');
    expect(formatShare(1, 3)).toBe('33.33%');
    expect(formatShare(400, 400)).toBe('100%');
    expect(formatShare(0, 0)).toBe('n/a');
  });
});

describe('summarize', () => {
  it('writes the headline and statements from the actual result', () => {
    const { event, before, after } = lateRsvp();
    const s = summarize(buildComparison(event, plan(after), before));
    expect(s.headline).toBe('5 new guests accommodated while 99.25% of existing guests kept their original tables.');
    expect(s.statements.map((t) => t.text)).toEqual([
      'Only 3 existing guests moved.',
      'No elderly or wheelchair-using guest moved.',
      'All hard constraints satisfied.',
    ]);
    expect(s.placement).toBe('Sharma family is split across 2 tables: T41 (2 guests) and T42 (3 guests). The tables are next to each other.');
  });

  it('does not say "only" when many guests moved, and reports violations', () => {
    const { event, before, after } = lateRsvp();
    for (let i = 30; i < 40; i++) after[event.guests[i].id] = 'T45';
    const p = plan(after, { metrics: { ...rsvpPlanFixture().metrics, hard_violations: 1, together_rank: 2 } });
    const s = summarize(buildComparison(event, p, before));
    expect(s.statements.map((t) => t.text)).toEqual([
      '13 existing guests moved.',
      'No elderly or wheelchair-using guest moved.',
      '1 hard constraint violation after the repair.',
    ]);
    expect(s.placement).not.toContain('next to each other');
  });

  it('reports the documented Sharma RSVP from its own numbers', () => {
    const c = buildComparison(eventAfterRsvpFixture(), rsvpPlanFixture(), solvePlanFixture().assignments);
    // docs/api.md lists 8 of the 400 guests: 3 of those 8 moved, so 5 of 8 kept their tables.
    expect(c).toMatchObject({ originalGuests: 8, unchanged: 5, protectedMoved: 0, hardViolations: 0, togetherRank: 1 });
    expect(summarize(c).headline).toBe('5 new guests accommodated while 62.5% of existing guests kept their original tables.');
    expect(summarize(c).placement).toBe(
      'Sharma family is split across 2 tables: T07 (2 guests) and T16 (3 guests). The tables are next to each other.',
    );
  });
});
