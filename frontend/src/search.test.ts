import { describe, expect, it } from 'vitest';
import { familyOf, matchesFilter, searchHall } from './search';
import { eventAfterRsvpFixture, eventFixture, rsvpPlanFixture, solvePlanFixture } from './test/apiExamples';

const event = eventFixture();
const seating = solvePlanFixture().assignments;

function find(query: string) {
  return searchHall(query, event.guests, seating, event.tables).results.map((r) => `${r.kind}:${r.id}`);
}

describe('searchHall', () => {
  it('finds guests by part of their name, ignoring case', () => {
    expect(find('rakesh')).toEqual(['guest:G375']);
    expect(find('UNCLE')).toEqual(['guest:G081', 'guest:G375']); // Uncle Mahesh, Uncle Rakesh: by name
    expect(find('arora')).toEqual(['guest:G002', 'guest:G003']);
    expect(find('ror')).toEqual(['guest:G002', 'guest:G003']);
  });

  it('finds a guest by id, a party by id, and a table with the guests seated there', () => {
    expect(find('g375')).toEqual(['guest:G375']);
    expect(find('P057')).toEqual(['guest:G201', 'guest:G200']); // party members, by name
    expect(find('t16')).toEqual(['table:T16', 'guest:G201', 'guest:G200']);
  });

  it('describes each match, so guests with the same name can be told apart', () => {
    const twins = [...event.guests, { ...event.guests[1], id: 'G999', party_id: 'P099' }];
    const results = searchHall('Arjun Arora', twins, { ...seating, G999: 'T35' }, event.tables).results;
    expect(results.map((r) => [r.label, r.detail])).toEqual([
      ['Arjun Arora', 'G002 · party P002 · table T26 (normal)'],
      ['Arjun Arora', 'G999 · party P099 · table T35 (draughty)'],
    ]);
    const [table] = searchHall('T07', event.guests, seating, event.tables).results;
    expect(table).toEqual({ kind: 'table', id: 'T07', label: 'Table T07', detail: 'normal zone, accessible, 1 guest' });
  });

  it('only lists guests in the plan shown, and nothing for a blank query', () => {
    const after = eventAfterRsvpFixture();
    expect(searchHall('sharma', after.guests, seating, after.tables).total).toBe(0); // not seated in version 1
    expect(searchHall('sharma', after.guests, rsvpPlanFixture().assignments, after.tables).total).toBe(5);
    expect(searchHall('   ', event.guests, seating, event.tables)).toEqual({ results: [], total: 0 });
  });

  it('caps the list, and says how many matched', () => {
    const { results, total } = searchHall('g', event.guests, seating, event.tables, 3);
    expect(results).toHaveLength(3);
    expect(total).toBe(event.guests.length);
  });
});

describe('familyOf', () => {
  it('lists a party with its tables, and whether it sits together', () => {
    const arora = familyOf('G002', event.guests, seating)!;
    expect(arora.partyId).toBe('P002');
    expect(arora.members.map((m) => m.guest.id)).toEqual(['G002', 'G003']);
    expect(arora.tables).toEqual([{ table: 'T26', members: 2 }]);
    expect(arora.together).toBe(true);

    const after = eventAfterRsvpFixture();
    const sharma = familyOf('G403', after.guests, rsvpPlanFixture().assignments)!;
    expect(sharma.members).toHaveLength(5);
    expect(sharma.tables).toEqual([
      { table: 'T07', members: 2 },
      { table: 'T16', members: 3 },
    ]);
    expect(sharma.together).toBe(false);
    expect(familyOf('nobody', event.guests, seating)).toBeNull();
  });
});

describe('matchesFilter', () => {
  it('picks elders, wheelchair users, moved and new guests', () => {
    const [lata, arjun] = event.guests;
    const none = new Set<string>();
    expect(matchesFilter('all', arjun, none, none)).toBe(true);
    expect(matchesFilter('elders', lata, none, none)).toBe(true);
    expect(matchesFilter('elders', arjun, none, none)).toBe(false);
    expect(matchesFilter('wheelchair', lata, none, none)).toBe(true);
    expect(matchesFilter('moved', arjun, new Set(['G002']), none)).toBe(true);
    expect(matchesFilter('new', arjun, none, none)).toBe(false);
  });
});
