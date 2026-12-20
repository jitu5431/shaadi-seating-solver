import { describe, expect, it } from 'vitest';
import { HEIGHT, PRESETS, SAMPLE_GUESTS, WIDTH, addTables, allItems, chairs, keepInside, newItem, nextId, parseGuests, tableSize, tablesOf } from './venue';

describe('venue', () => {
  it.each(PRESETS)('$name: everything is inside, ids are unique, and tables do not overlap anything', ({ venue }) => {
    const items = allItems(venue);
    expect(new Set(items.map((i) => i.id)).size).toBe(items.length);
    expect(tablesOf(venue).length).toBeGreaterThan(0);
    for (const i of items) expect(keepInside(i)).toEqual(i);
    for (const { items: onFloor } of venue.floors)
      for (const t of onFloor.filter((i) => i.type === 'table'))
        for (const o of onFloor)
          if (o !== t) expect(Math.abs(o.x - t.x) >= (o.w + t.w) / 2 || Math.abs(o.y - t.y) >= (o.h + t.h) / 2).toBe(true);
  });

  it('the first preset seats the sample guests', () => {
    const seats = tablesOf(PRESETS[0].venue).reduce((n, t) => n + t.seats!, 0);
    expect(seats).toBeGreaterThan(SAMPLE_GUESTS.reduce((n, g) => n + (g.wheelchair ? 2 : 1), 0));
  });

  it.each(['round', 'long'] as const)('a %s table has a chair per seat, with room for each', (shape) => {
    for (const seats of [1, 2, 7, 10, 30]) {
      const spots = chairs({ id: 'T1', type: 'table', x: 0, y: 0, label: '', seats, shape, ...tableSize(seats, shape) });
      expect(spots).toHaveLength(seats);
      spots.forEach((a, i) => spots.slice(i + 1).forEach((b) => expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(1.4)));
    }
  });

  it('adds only the tables that fit, on the floor asked for', () => {
    const empty = { floors: [{ name: 'A', stepFree: true, items: [] }, { name: 'B', stepFree: true, items: [] }] };
    const some = addTables(empty, 1, 5, 8);
    expect(some.added).toBe(5);
    expect(some.venue.floors.map((f) => f.items.length)).toEqual([0, 5]);
    expect(addTables(empty, 0, 60, 30).added).toBeLessThan(60);
  });

  it('keeps items on the floor and gives new ids after the highest', () => {
    const venue = PRESETS[2].venue;
    const stage = newItem(venue, 'stage', { x: 0, y: 999 });
    expect(stage.x - stage.w / 2).toBe(0);
    expect(stage.y + stage.h / 2).toBe(HEIGHT);
    expect(newItem(venue, 'area', { x: 50, y: 30, w: 500, h: 4 }).w).toBe(WIDTH);
    expect(nextId(venue, 'table')).toBe('T2');
  });
});

describe('parseGuests', () => {
  it('reads commas and tabs, skips a header, and returns the lines it cannot use', () => {
    const { guests, bad } = parseGuests('Name, Age\nKamla Sharma, 76, Sharma family, yes\nRavi\t30\n\nNo Age\nOld, 200');
    expect(guests).toEqual([
      { name: 'Kamla Sharma', age: 76, group: 'Sharma family', wheelchair: true },
      { name: 'Ravi', age: 30, group: '', wheelchair: false },
    ]);
    expect(bad).toEqual(['No Age', 'Old, 200']);
  });
});
