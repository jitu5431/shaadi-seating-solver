import { useRef, useState } from 'react';
import type { KeyboardEvent, PointerEvent } from 'react';
import type { ItemType, Venue, VenueItem } from '../types';
import {
  HEIGHT,
  ITEMS,
  ITEM_TYPES,
  MAX_FLOORS,
  MAX_ITEMS,
  WIDTH,
  addTables,
  allItems,
  itemName,
  keepInside,
  newItem,
  nextId,
  seatsOf,
  tableSize,
  tablesOf,
  withFloor,
} from '../venue';
import { FloorTabs, VenueCanvas } from './VenueCanvas';

interface Props {
  venue: Venue;
  dirty: boolean;
  busy: boolean;
  onChange: (venue: Venue) => void;
  onSave: () => void;
}

type Point = { x: number; y: number };
type Gesture =
  | { kind: 'draw'; type: ItemType; from: Point; to: Point }
  | { kind: 'move' | 'resize'; item: VenueItem; from: Point; now: VenueItem };

/** A drag shorter than this is a click: place the item at its usual size. */
const CLICK = 2;

const boxOf = (a: Point, b: Point) => ({
  x: (a.x + b.x) / 2,
  y: (a.y + b.y) / 2,
  w: Math.max(2, Math.abs(a.x - b.x)),
  h: Math.max(2, Math.abs(a.y - b.y)),
});

export function VenueEditor({ venue, dirty, busy, onChange, onSave }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const [floorIndex, setFloorIndex] = useState(0);
  const [tool, setTool] = useState<ItemType | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [gesture, setGesture] = useState<Gesture | null>(null);
  const [history, setHistory] = useState<Venue[]>([]);
  const [many, setMany] = useState({ count: 6, seats: 8 });
  const [note, setNote] = useState('');

  const current = Math.min(floorIndex, venue.floors.length - 1);
  const floor = venue.floors[current];
  const selected = floor.items.find((i) => i.id === selectedId) ?? null;
  const full = allItems(venue).length >= MAX_ITEMS;

  function commit(next: Venue) {
    setHistory((h) => [...h.slice(-49), venue]);
    setNote('');
    onChange(next);
  }

  function undo() {
    const last = history[history.length - 1];
    if (!last) return;
    setHistory(history.slice(0, -1));
    onChange(last);
  }

  const replace = (item: VenueItem) =>
    commit(withFloor(venue, current, (f) => ({ ...f, items: f.items.map((i) => (i.id === item.id ? keepInside(item) : i)) })));

  function add(item: VenueItem) {
    commit(withFloor(venue, current, (f) => ({ ...f, items: [...f.items, item] })));
    setSelectedId(item.id);
  }

  function remove(id: string) {
    commit(withFloor(venue, current, (f) => ({ ...f, items: f.items.filter((i) => i.id !== id) })));
    setSelectedId(null);
  }

  function setTable(item: VenueItem, change: Partial<Pick<VenueItem, 'seats' | 'shape' | 'elders'>>) {
    const next = { ...item, ...change };
    replace({ ...next, ...tableSize(next.seats ?? 8, next.shape ?? 'round') });
  }

  // ---- drawing, moving and resizing ----

  function pointAt(e: PointerEvent): Point {
    const box = svg.current!.getBoundingClientRect();
    return {
      x: Math.min(WIDTH, Math.max(0, ((e.clientX - box.left) / box.width) * WIDTH)),
      y: Math.min(HEIGHT, Math.max(0, ((e.clientY - box.top) / box.height) * HEIGHT)),
    };
  }

  function start(e: PointerEvent, next: Gesture) {
    if (e.button !== 0) return;
    svg.current!.setPointerCapture(e.pointerId);
    setGesture(next);
  }

  function pressCanvas(e: PointerEvent<SVGSVGElement>) {
    if (tool) start(e, { kind: 'draw', type: tool, from: pointAt(e), to: pointAt(e) });
    else setSelectedId(null);
  }

  function pressItem(item: VenueItem, e: PointerEvent, kind: 'move' | 'resize' = 'move') {
    if (tool) return; // drawing over an item: the canvas handles it
    e.stopPropagation();
    setSelectedId(item.id);
    start(e, { kind, item, from: pointAt(e), now: item });
  }

  function drag(e: PointerEvent) {
    if (!gesture) return;
    const to = pointAt(e);
    if (gesture.kind === 'draw') return setGesture({ ...gesture, to });
    const { item, from } = gesture;
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    if (gesture.kind === 'move') return setGesture({ ...gesture, now: keepInside({ ...item, x: item.x + dx, y: item.y + dy }) });
    // The top left corner stays where it is.
    const w = Math.max(2, item.w + dx);
    const h = Math.max(2, item.h + dy);
    setGesture({ ...gesture, now: keepInside({ ...item, w, h, x: item.x + (w - item.w) / 2, y: item.y + (h - item.h) / 2 }) });
  }

  function drop() {
    if (!gesture) return;
    setGesture(null);
    if (gesture.kind !== 'draw') {
      const { item, now } = gesture;
      if (now.x !== item.x || now.y !== item.y || now.w !== item.w || now.h !== item.h) replace(now);
      return;
    }
    const { type, from, to } = gesture;
    const box = boxOf(from, to);
    const click = box.w <= CLICK && box.h <= CLICK;
    add(newItem(venue, type, click ? from : box));
    setTool(null);
  }

  function itemKey(item: VenueItem, e: KeyboardEvent) {
    const step: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    if (e.key in step) {
      e.preventDefault();
      setSelectedId(item.id);
      replace({ ...item, x: item.x + step[e.key][0], y: item.y + step[e.key][1] });
    } else if (e.key === 'Delete' || e.key === 'Backspace') {
      e.preventDefault();
      remove(item.id);
    }
  }

  const shown =
    gesture && gesture.kind !== 'draw'
      ? { ...floor, items: floor.items.map((i) => (i.id === gesture.item.id ? gesture.now : i)) }
      : floor;
  const handle = shown.items.find((i) => i.id === selectedId && i.type !== 'table');
  const outline = gesture?.kind === 'draw' ? boxOf(gesture.from, gesture.to) : null;

  // ---- floors ----

  function addFloor() {
    const name = ['Ground floor', 'First floor', 'Second floor', 'Third floor'][venue.floors.length] ?? `Floor ${venue.floors.length}`;
    commit({ floors: [...venue.floors, { name, stepFree: false, items: [] }] });
    setFloorIndex(venue.floors.length);
    setSelectedId(null);
  }

  function removeFloor() {
    commit({ floors: venue.floors.filter((_, i) => i !== current) });
    setFloorIndex(Math.max(0, current - 1));
    setSelectedId(null);
  }

  function addMany() {
    const { venue: next, added } = addTables(venue, current, many.count, many.seats);
    if (added) commit(next);
    setNote(added === many.count ? '' : `Only ${added} of ${many.count} tables fit on this floor. Move or remove something to make room.`);
  }

  const tables = tablesOf(venue);

  return (
    <section aria-labelledby="venue-title">
      <div className="bar">
        <div>
          <h2 id="venue-title">Draw your venue</h2>
          <p className="hint">
            {tables.length} tables, {seatsOf(tables)} seats on {venue.floors.length} {venue.floors.length === 1 ? 'floor' : 'floors'}
          </p>
        </div>
        <div className="actions">
          <button type="button" onClick={undo} disabled={!history.length}>
            Undo
          </button>
          <button type="button" className="primary" onClick={onSave} disabled={!dirty || busy}>
            {dirty ? 'Save venue' : 'Saved'}
          </button>
        </div>
      </div>

      <div className="bar floor-bar">
        <FloorTabs
          floors={venue.floors}
          current={current}
          onChange={(i) => {
            setFloorIndex(i);
            setSelectedId(null);
          }}
        />
        <button type="button" onClick={addFloor} disabled={venue.floors.length >= MAX_FLOORS}>
          Add floor
        </button>
      </div>

      <div className="tools" role="group" aria-label="Add to the plan">
        {ITEM_TYPES.map((type) => (
          <button
            key={type}
            type="button"
            className={`tool ${type}`}
            aria-pressed={tool === type}
            disabled={full}
            onClick={() => setTool(tool === type ? null : type)}
          >
            {ITEMS[type].name}
          </button>
        ))}
      </div>
      <p className="hint" role="status">
        {tool === 'table'
          ? 'Click on the plan to put the table there.'
          : tool
            ? `Drag on the plan to draw the ${ITEMS[tool].name.toLowerCase()}.`
            : 'Pick something to add, or drag what is on the plan to move it.'}
      </p>

      <div className="split">
        <VenueCanvas
          svgRef={svg}
          floor={shown}
          selected={selectedId}
          className={tool ? 'editing drawing' : 'editing'}
          canSelect={() => true}
          onSelect={(i) => !tool && setSelectedId(i.id)}
          onItemPointerDown={pressItem}
          onItemKeyDown={itemKey}
          onPointerDown={pressCanvas}
          onPointerMove={drag}
          onPointerUp={drop}
          onPointerCancel={() => setGesture(null)}
        >
          {outline && tool !== 'table' && (
            <rect x={outline.x - outline.w / 2} y={outline.y - outline.h / 2} width={outline.w} height={outline.h} className="outline" />
          )}
          {handle && (
            <rect
              x={handle.x + handle.w / 2 - 1}
              y={handle.y + handle.h / 2 - 1}
              width={2}
              height={2}
              className="handle"
              data-testid="resize"
              onPointerDown={(e) => pressItem(handle, e, 'resize')}
            />
          )}
        </VenueCanvas>

        <aside className="panel">
          {selected ? (
            <>
              <h3>{itemName(selected)}</h3>
              <label>
                Name
                <input
                  value={selected.label}
                  maxLength={40}
                  placeholder={itemName({ ...selected, label: '' })}
                  onChange={(e) => replace({ ...selected, label: e.target.value })}
                />
              </label>
              {selected.type === 'table' && (
                <>
                  <label>
                    Seats
                    <input
                      key={selected.id}
                      type="number"
                      min={1}
                      max={30}
                      defaultValue={selected.seats}
                      onChange={(e) => {
                        const seats = Number(e.target.value);
                        if (Number.isInteger(seats) && seats >= 1 && seats <= 30) setTable(selected, { seats });
                      }}
                    />
                  </label>
                  <label>
                    Shape
                    <select value={selected.shape} onChange={(e) => setTable(selected, { shape: e.target.value as 'round' | 'long' })}>
                      <option value="round">Round</option>
                      <option value="long">Long</option>
                    </select>
                  </label>
                  <label className="check">
                    <input type="checkbox" checked={selected.elders ?? false} onChange={(e) => setTable(selected, { elders: e.target.checked })} />
                    Elders first (70 and over)
                  </label>
                </>
              )}
              <div className="actions">
                <button
                  type="button"
                  disabled={full}
                  onClick={() => add(keepInside({ ...selected, id: nextId(venue, selected.type), label: '', x: selected.x + 4, y: selected.y + 4 }))}
                >
                  Duplicate
                </button>
                <button type="button" className="danger" onClick={() => remove(selected.id)}>
                  Delete
                </button>
              </div>
            </>
          ) : (
            <>
              <h3>This floor</h3>
              <label>
                Name
                <input
                  value={floor.name}
                  maxLength={40}
                  onChange={(e) => commit(withFloor(venue, current, (f) => ({ ...f, name: e.target.value })))}
                />
              </label>
              <label className="check">
                <input
                  type="checkbox"
                  checked={floor.stepFree}
                  onChange={(e) => commit(withFloor(venue, current, (f) => ({ ...f, stepFree: e.target.checked })))}
                />
                Wheelchairs can get here
              </label>
              {venue.floors.length > 1 && (
                <button type="button" className="danger" onClick={removeFloor}>
                  Delete floor
                </button>
              )}
              <h3>Add many tables</h3>
              <div className="pair">
                <label>
                  Tables
                  <input type="number" min={1} max={60} value={many.count} onChange={(e) => setMany({ ...many, count: Number(e.target.value) })} />
                </label>
                <label>
                  Seats each
                  <input type="number" min={1} max={30} value={many.seats} onChange={(e) => setMany({ ...many, seats: Number(e.target.value) })} />
                </label>
              </div>
              <button type="button" onClick={addMany} disabled={full || many.count < 1 || many.seats < 1 || many.seats > 30}>
                Add tables
              </button>
              {note && (
                <p className="hint" role="status">
                  {note}
                </p>
              )}
            </>
          )}
        </aside>
      </div>
    </section>
  );
}
