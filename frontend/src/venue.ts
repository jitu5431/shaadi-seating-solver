import type { Floor, GuestDraft, ItemType, Venue, VenueItem } from './types';

// A floor is 100 units wide and 60 deep, as in the API. An item's x and y are its centre.
export const WIDTH = 100;
export const HEIGHT = 60;
export const MAX_FLOORS = 6;
export const MAX_ITEMS = 200;

export const ITEMS: Record<ItemType, { name: string; w: number; h: number }> = {
  table: { name: 'Table', w: 4, h: 4 },
  food: { name: 'Eating area', w: 26, h: 14 },
  stage: { name: 'Stage', w: 26, h: 8 },
  dance: { name: 'Dance floor', w: 18, h: 14 },
  entrance: { name: 'Entrance', w: 10, h: 3 },
  stairs: { name: 'Stairs / lift', w: 12, h: 7 },
  washroom: { name: 'Washroom', w: 12, h: 7 },
  area: { name: 'Other area', w: 16, h: 10 },
};
export const ITEM_TYPES = Object.keys(ITEMS) as ItemType[];

export const round1 = (n: number) => Math.round(n * 10) / 10;
const clamp = (n: number, low: number, high: number) => Math.min(high, Math.max(low, n));

/** A table grows with its seats, so every chair has room. */
export function tableSize(seats: number, shape: 'round' | 'long'): { w: number; h: number } {
  if (shape === 'long') return { w: round1(Math.ceil(seats / 2) * 1.7 + 0.6), h: 2.6 };
  const d = round1(2 * Math.max(2, seats * 0.27 - 0.6));
  return { w: d, h: d };
}

const CHAIR_GAP = 1.1;

/** Chair positions relative to the table's centre, one per seat. */
export function chairs(item: VenueItem): { x: number; y: number }[] {
  const seats = item.seats ?? 0;
  if (item.shape === 'long') {
    const top = Math.ceil(seats / 2);
    return Array.from({ length: seats }, (_, i) => {
      const upper = i < top;
      const inRow = upper ? top : seats - top;
      const n = upper ? i : i - top;
      return { x: (n - (inRow - 1) / 2) * 1.7, y: (item.h / 2 + CHAIR_GAP) * (upper ? -1 : 1) };
    });
  }
  const r = item.w / 2 + CHAIR_GAP;
  return Array.from({ length: seats }, (_, i) => {
    const a = (i / seats) * 2 * Math.PI - Math.PI / 2;
    return { x: r * Math.cos(a), y: r * Math.sin(a) };
  });
}

/** Keep an item, with a table's chairs, inside the floor. */
export function keepInside(item: VenueItem): VenueItem {
  const margin = item.type === 'table' ? 2 : 0;
  const w = Math.min(item.w, WIDTH);
  const h = Math.min(item.h, HEIGHT);
  return {
    ...item,
    w: round1(w),
    h: round1(h),
    x: round1(clamp(item.x, w / 2 + margin, WIDTH - w / 2 - margin)),
    y: round1(clamp(item.y, h / 2 + margin, HEIGHT - h / 2 - margin)),
  };
}

export const allItems = (venue: Venue): VenueItem[] => venue.floors.flatMap((f) => f.items);
export const tablesOf = (venue: Venue): VenueItem[] => allItems(venue).filter((i) => i.type === 'table');
export const seatsOf = (items: VenueItem[]): number => items.reduce((n, i) => n + (i.seats ?? 0), 0);

export function nextId(venue: Venue, type: ItemType): string {
  const prefix = type === 'table' ? 'T' : 'A';
  const used = allItems(venue).map((i) => (i.id.startsWith(prefix) ? Number(i.id.slice(1)) || 0 : 0));
  return `${prefix}${Math.max(0, ...used) + 1}`;
}

export function itemName(item: VenueItem): string {
  if (item.label) return item.label;
  return item.type === 'table' ? `Table ${item.id.replace(/^T/, '')}` : ITEMS[item.type].name;
}

export function newItem(venue: Venue, type: ItemType, at: { x: number; y: number; w?: number; h?: number }, seats = 8): VenueItem {
  const size = type === 'table' ? tableSize(seats, 'round') : { w: at.w ?? ITEMS[type].w, h: at.h ?? ITEMS[type].h };
  const base = { id: nextId(venue, type), type, x: at.x, y: at.y, ...size, label: '' };
  return keepInside(type === 'table' ? { ...base, seats, shape: 'round', elders: false } : base);
}

export function withFloor(venue: Venue, index: number, change: (floor: Floor) => Floor): Venue {
  return { floors: venue.floors.map((f, i) => (i === index ? change(f) : f)) };
}

function overlaps(a: VenueItem, b: VenueItem): boolean {
  const pad = (i: VenueItem) => (i.type === 'table' ? 2 : 0);
  return (
    Math.abs(a.x - b.x) < (a.w + b.w) / 2 + pad(a) + pad(b) && Math.abs(a.y - b.y) < (a.h + b.h) / 2 + pad(a) + pad(b)
  );
}

/** Add up to ``count`` round tables in rows, wherever the floor is free. */
export function addTables(venue: Venue, floor: number, count: number, seats: number): { venue: Venue; added: number } {
  let next = venue;
  let added = 0;
  const { w } = tableSize(seats, 'round');
  const step = w + 4.4;
  for (let y = w / 2 + 2.2; y <= HEIGHT - w / 2 - 2 && added < count; y += step) {
    for (let x = w / 2 + 2.2; x <= WIDTH - w / 2 - 2 && added < count; x += step) {
      if (allItems(next).length >= MAX_ITEMS) return { venue: next, added };
      const item = newItem(next, 'table', { x, y }, seats);
      if (next.floors[floor].items.some((other) => overlaps(item, other))) continue;
      next = withFloor(next, floor, (f) => ({ ...f, items: [...f.items, item] }));
      added++;
    }
  }
  return { venue: next, added };
}

// ---- starting points ----

type Spot = [type: ItemType, x: number, y: number, w: number, h: number, label?: string];

function floorWith(venue: Venue, name: string, stepFree: boolean, spots: Spot[]): Venue {
  let next: Venue = { floors: [...venue.floors, { name, stepFree, items: [] }] };
  for (const [type, x, y, w, h, label = ''] of spots) {
    const item = { ...newItem(next, type, { x, y, w, h }), label };
    next = withFloor(next, next.floors.length - 1, (f) => ({ ...f, items: [...f.items, item] }));
  }
  return next;
}

/** The first tables of a floor kept for elders. */
function forElders(venue: Venue, floor: number, count: number): Venue {
  let left = count;
  return withFloor(venue, floor, (f) => ({
    ...f,
    items: f.items.map((i) => (i.type === 'table' && left-- > 0 ? { ...i, elders: true } : i)),
  }));
}

function tablesAt(venue: Venue, floor: number, columns: number[], rows: number[], seats: number, shape: 'round' | 'long' = 'round'): Venue {
  let next = venue;
  for (const y of rows) {
    for (const x of columns) {
      const item = { ...newItem(next, 'table', { x, y }, seats), shape, ...tableSize(seats, shape) };
      next = withFloor(next, floor, (f) => ({ ...f, items: [...f.items, item] }));
    }
  }
  return next;
}

function hall(): Venue {
  const v = floorWith({ floors: [] }, 'Main hall', true, [
    ['stage', 36, 7, 34, 9],
    ['food', 86, 30, 24, 54],
    ['entrance', 36, 58, 14, 3],
  ]);
  return forElders(tablesAt(v, 0, [8, 22, 36, 50, 64], [20, 33, 46], 8), 0, 3);
}

function twoFloors(): Venue {
  let v = floorWith({ floors: [] }, 'Ground floor', true, [
    ['stage', 50, 7, 34, 9],
    ['dance', 50, 26, 26, 18],
    ['entrance', 50, 58, 14, 3],
    ['stairs', 93, 55, 12, 7],
  ]);
  v = tablesAt(v, 0, [10, 25, 75, 90], [9, 22, 35], 8);
  v = forElders(tablesAt(v, 0, [10, 25, 42, 58, 75], [47], 8), 0, 3);
  v = floorWith(v, 'First floor', false, [
    ['food', 50, 8, 60, 12, 'Dinner buffet'],
    ['stairs', 93, 55, 12, 7],
    ['washroom', 7, 55, 12, 7],
  ]);
  return tablesAt(v, 1, [30, 70], [24, 36, 48], 12, 'long');
}

function blank(): Venue {
  const v: Venue = { floors: [{ name: 'Ground floor', stepFree: true, items: [] }] };
  return withFloor(v, 0, (f) => ({ ...f, items: [newItem(v, 'table', { x: 50, y: 30 })] }));
}

export const PRESETS: { name: string; about: string; venue: Venue }[] = [
  { name: 'One hall', about: 'Stage, round tables and an eating area', venue: hall() },
  { name: 'Two floors', about: 'Tables below, dinner upstairs', venue: twoFloors() },
  { name: 'Draw my own', about: 'Start from one table', venue: blank() },
];

// ---- guests ----

/** Guests from pasted lines: name, age, group, wheelchair. Tabs (from a spreadsheet) work too. */
export function parseGuests(text: string): { guests: GuestDraft[]; bad: string[] } {
  const guests: GuestDraft[] = [];
  const bad: string[] = [];
  for (const line of text.split(/\r?\n/)) {
    if (!line.trim()) continue;
    const [name = '', age = '', group = '', chair = ''] = line.split(line.includes('\t') ? '\t' : ',').map((p) => p.trim());
    const years = Number(age);
    if (/^name$/i.test(name)) continue;
    if (!name || age === '' || !Number.isInteger(years) || years < 0 || years > 120) bad.push(line.trim());
    else guests.push({ name, age: years, group, wheelchair: /^(y|yes|true|1|wheelchair)$/i.test(chair) });
  }
  return { guests, bad };
}

const FAMILIES = ['Sharma', 'Verma', 'Iyer', 'Khan', 'Patel', 'Das', 'Singh', 'Rao', 'Gupta', 'Mehta'];
const PEOPLE: [name: string, age: number][] = [['Kamla', 76], ['Suresh', 52], ['Anita', 48], ['Rohan', 24], ['Diya', 12]];

/** Made-up guests for a first try: ten families of five. */
export const SAMPLE_GUESTS: GuestDraft[] = FAMILIES.flatMap((family, i) =>
  PEOPLE.map(([name, age], j) => ({ name: `${name} ${family}`, age: age + (i % 4), group: `${family} family`, wheelchair: j === 0 && i % 5 === 0 })),
);
