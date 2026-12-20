import { useState } from 'react';
import type { Board, Guest } from '../types';
import { itemName } from '../venue';
import { FloorTabs, VenueCanvas } from './VenueCanvas';

interface Props {
  board: Board;
  unsaved: boolean;
  busy: boolean;
  arranging: boolean;
  onArrange: () => void;
  onFree: (guest: Guest) => void;
}

export function Seating({ board, unsaved, busy, arranging, onArrange, onFree }: Props) {
  const [floorIndex, setFloorIndex] = useState(0);
  const [tableId, setTableId] = useState<string | null>(null);
  const [search, setSearch] = useState('');
  const [leaving, setLeaving] = useState<string | null>(null);
  const { venue, guests, assignments, seats } = board;

  const seated = new Map<string, Guest[]>();
  if (assignments) for (const g of guests) seated.set(assignments[g.id], [...(seated.get(assignments[g.id]) ?? []), g]);

  const current = Math.min(floorIndex, venue.floors.length - 1);
  const floor = venue.floors[current];
  const table = floor.items.find((i) => i.id === tableId);
  const words = search.trim().toLowerCase();
  const found = words ? guests.filter((g) => `${g.name} ${g.group}`.toLowerCase().includes(words)) : [];
  const tableNames = new Map(venue.floors.flatMap((f) => f.items.map((i) => [i.id, itemName(i)])));

  function show(guest: Guest) {
    const id = assignments![guest.id];
    setFloorIndex(venue.floors.findIndex((f) => f.items.some((i) => i.id === id)));
    setTableId(id);
  }

  const arrange = (
    <button type="button" className={assignments && !unsaved ? '' : 'primary'} onClick={onArrange} disabled={busy || (!guests.length && !unsaved)}>
      {arranging ? 'Arranging…' : assignments ? 'Arrange again' : 'Arrange everyone'}
    </button>
  );

  return (
    <section aria-labelledby="seating-title">
      <div className="bar">
        <div>
          <h2 id="seating-title">Seating</h2>
          <p className="hint">
            {assignments
              ? `${guests.length} guests seated, ${seats.total - seats.used} seats free`
              : guests.length || unsaved
                ? 'Groups sit together, and elders get their tables first.'
                : 'Add guests first. Then this button seats everyone.'}
            {unsaved && ' Your unsaved changes will be saved first.'}
          </p>
        </div>
        {arrange}
      </div>

      <FloorTabs
        floors={venue.floors}
        current={current}
        onChange={(i) => {
          setFloorIndex(i);
          setTableId(null);
        }}
      />
      <div className="split">
        <div>
          <VenueCanvas
            floor={floor}
            seated={assignments ? seated : undefined}
            selected={tableId}
            highlight={new Set(found.map((g) => g.id))}
            canSelect={(i) => assignments !== null && i.type === 'table'}
            onSelect={(i) => {
              setTableId(i.id);
              setLeaving(null);
            }}
          />
          {assignments && (
            <p className="legend">
              <span className="key taken" /> Taken <span className="key free" /> Free <span className="key found" /> Found by search{' '}
              <span className="key elders" /> Elders first
            </p>
          )}
        </div>
        <aside className="panel">
          {!assignments ? (
            <p className="hint">Once everyone is arranged, click a table to see who sits there.</p>
          ) : (
            <>
              <label>
                Find a guest or group
                <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
              </label>
              {words && (
                <ul className="people found-list">
                  {found.slice(0, 12).map((g) => (
                    <li key={g.id}>
                      <button type="button" className="quiet" onClick={() => show(g)}>
                        {g.name}, {tableNames.get(assignments[g.id])}
                      </button>
                    </li>
                  ))}
                  {!found.length && <li className="hint">Nobody by that name.</li>}
                  {found.length > 12 && <li className="hint">and {found.length - 12} more</li>}
                </ul>
              )}
              {table ? (
                <>
                  <h3>{itemName(table)}</h3>
                  <ul className="people">
                    {(seated.get(table.id) ?? []).map((g) => (
                      <li key={g.id}>
                        <span>
                          {g.name}
                          <small>
                            {g.age}
                            {g.group && `, ${g.group}`}
                            {g.wheelchair && ', wheelchair'}
                          </small>
                        </span>
                        {leaving === g.id ? (
                          <button
                            type="button"
                            className="danger"
                            disabled={busy}
                            onClick={() => {
                              setLeaving(null);
                              onFree(g);
                            }}
                          >
                            Yes, free it
                          </button>
                        ) : (
                          <button type="button" className="quiet" aria-label={`${g.name} is not coming`} onClick={() => setLeaving(g.id)}>
                            Not coming
                          </button>
                        )}
                      </li>
                    ))}
                    {!seated.get(table.id)?.length && <li className="hint">Nobody sits here yet.</li>}
                  </ul>
                  <p className="hint">A freed seat goes straight to the first person waiting in Requests.</p>
                </>
              ) : (
                <p className="hint">Click a table to see who sits there.</p>
              )}
            </>
          )}
        </aside>
      </div>
    </section>
  );
}
