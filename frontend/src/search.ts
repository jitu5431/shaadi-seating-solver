// Finding guests on the floor plan: search, quick filters and families. Everything works
// on the event and plan the page has already loaded.
import { plural } from './plan';
import type { Guest, Table, Zone } from './types';

export type Seating = Record<string, string>;

export interface SearchResult {
  kind: 'guest' | 'table';
  /** A guest id or a table id. */
  id: string;
  label: string;
  detail: string;
}

const ZONE: Record<Zone, string> = { warm: 'warm', normal: 'normal', draughty: 'draughty' };

/**
 * Guests and tables matching a query, case-insensitive and partial: a guest's name, guest id,
 * party id or table id, and a table's id. Exact ids come first, then names that start with
 * the query, then other matches. The detail line tells guests with the same name apart.
 */
export function searchHall(
  query: string,
  guests: Guest[],
  seating: Seating,
  tables: Table[],
  limit = 20,
): { results: SearchResult[]; total: number } {
  const q = query.trim().toLowerCase();
  if (q === '') return { results: [], total: 0 };
  const tableById = new Map(tables.map((t) => [t.id, t]));
  const seatedAt = new Map<string, number>();
  for (const table of Object.values(seating)) seatedAt.set(table, (seatedAt.get(table) ?? 0) + 1);

  const scored: { rank: number; sort: string; result: SearchResult }[] = [];
  for (const table of tables) {
    const id = table.id.toLowerCase();
    if (!id.includes(q)) continue;
    scored.push({
      rank: id === q ? 0 : 3,
      sort: table.id,
      result: {
        kind: 'table',
        id: table.id,
        label: `Table ${table.id}`,
        detail: `${ZONE[table.zone]} zone${table.accessible ? ', accessible' : ''}, ${plural(seatedAt.get(table.id) ?? 0, 'guest')}`,
      },
    });
  }
  for (const guest of guests) {
    const tableId = seating[guest.id];
    if (tableId === undefined) continue; // not in the plan shown
    const name = guest.name.toLowerCase();
    const id = guest.id.toLowerCase();
    const party = guest.party_id.toLowerCase();
    const table = tableId.toLowerCase();
    let rank: number;
    if (id === q || party === q) rank = 0;
    else if (name.startsWith(q) || name.split(/\s+/).some((word) => word.startsWith(q))) rank = 1;
    else if (name.includes(q)) rank = 2;
    else if (id.includes(q) || party.includes(q)) rank = 3;
    else if (table.includes(q)) rank = 4;
    else continue;
    const zone = tableById.get(tableId)?.zone;
    scored.push({
      rank,
      sort: `${guest.name} ${guest.id}`,
      result: {
        kind: 'guest',
        id: guest.id,
        label: guest.name,
        detail: `${guest.id} · party ${guest.party_id} · table ${tableId}${zone ? ` (${ZONE[zone]})` : ''}`,
      },
    });
  }
  scored.sort((a, b) => a.rank - b.rank || a.sort.localeCompare(b.sort));
  return { results: scored.slice(0, limit).map((s) => s.result), total: scored.length };
}

export type FilterId = 'all' | 'elders' | 'wheelchair' | 'moved' | 'new';

export const FILTERS: { id: FilterId; label: string }[] = [
  { id: 'all', label: 'All guests' },
  { id: 'elders', label: 'Elders' },
  { id: 'wheelchair', label: 'Wheelchair users' },
  { id: 'moved', label: 'Moved guests' },
  { id: 'new', label: 'Newly added guests' },
];

export function matchesFilter(filter: FilterId, guest: Guest, moved: Set<string>, added: Set<string>): boolean {
  switch (filter) {
    case 'all':
      return true;
    case 'elders':
      return guest.is_elder;
    case 'wheelchair':
      return guest.uses_wheelchair;
    case 'moved':
      return moved.has(guest.id);
    case 'new':
      return added.has(guest.id);
  }
}

export interface Family {
  partyId: string;
  members: { guest: Guest; table: string | null }[];
  /** The tables the party sits at, with how many members at each. */
  tables: { table: string; members: number }[];
  /** Every member at one table. */
  together: boolean;
}

/** A guest's party: its members, their tables, and whether they sit together. */
export function familyOf(guestId: string, guests: Guest[], seating: Seating): Family | null {
  const guest = guests.find((g) => g.id === guestId);
  if (!guest) return null;
  const members = guests
    .filter((g) => g.party_id === guest.party_id && Object.hasOwn(seating, g.id))
    .map((g) => ({ guest: g, table: seating[g.id] ?? null }));
  const counts = new Map<string, number>();
  for (const m of members) if (m.table) counts.set(m.table, (counts.get(m.table) ?? 0) + 1);
  const tables = [...counts].map(([table, n]) => ({ table, members: n })).sort((a, b) => a.table.localeCompare(b.table));
  return { partyId: guest.party_id, members, tables, together: tables.length === 1 };
}
