import { useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from 'react';
import type { MovedGuest, RsvpComparison, TableChange } from '../comparison';
import { explainGuest, explainRule, explainTable, type ExplainContext, type Explained } from '../explain';
import { hallLayout, partyColors, plural, seating, seatsTaken, shortName, wheelchairSeats } from '../plan';
import { familyOf, FILTERS, matchesFilter, type FilterId, type SearchResult } from '../search';
import type { EventData, Guest, Plan, Table, Zone } from '../types';
import type { VenueLayout } from '../venues';
import { GuestSearch } from './GuestSearch';
import { HallMap } from './HallMap';
import { Icon } from './Icon';
import { SelectionPanel } from './SelectionPanel';

const ZONE_LABEL: Record<Zone, string> = { warm: 'Warm', normal: 'Normal', draughty: 'Draughty' };

function vars(values: Record<string, string | number>): CSSProperties {
  return values as CSSProperties;
}

export interface Selection {
  kind: 'guest' | 'table' | 'rule';
  id: string;
  /** How to bring it into view: centred (from search or a rule badge), or not at all (a click). */
  scroll?: 'center' | 'none';
}

export type PlanView = 'before' | 'after';

interface Props {
  event: EventData;
  plan: Plan | null;
  comparison: RsvpComparison | null;
  venue: VenueLayout | null;
  selection: Selection | null;
  onSelect(selection: Selection | null): void;
  view: PlanView;
  onView(view: PlanView): void;
  affectedOnly: boolean;
  onAffectedOnly(on: boolean): void;
}

const prefersReducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

/** The hall from the stage to the entrance: one card per table at its place, coloured by
 * zone, with a chip per guest. Search, filters and selections highlight guests and dim the
 * rest; nothing is removed, so the hall keeps its shape. */
export function FloorPlan({ event, plan, comparison, venue, selection, onSelect, view, onView, affectedOnly, onAffectedOnly }: Props) {
  const [filter, setFilter] = useState<FilterId>('all');
  const [focusGuest, setFocusGuest] = useState<string | null>(null);
  const hallRef = useRef<HTMLOListElement>(null);

  const before = comparison !== null && view === 'before';
  const shownSeating = useMemo(
    () => (before ? comparison!.previous : (plan?.assignments ?? null)),
    [before, comparison, plan],
  );
  const shownEvent = useMemo(
    () => (before && shownSeating ? { ...event, guests: event.guests.filter((g) => Object.hasOwn(shownSeating, g.id)) } : event),
    [before, event, shownSeating],
  );
  const hall = useMemo(() => hallLayout(event.tables), [event.tables]);
  const byTable = useMemo(() => seating(shownEvent, shownSeating), [shownEvent, shownSeating]);
  const colors = useMemo(() => partyColors(event, plan?.assignments ?? null), [event, plan]);
  const perWheelchair = wheelchairSeats(event);
  const moved = useMemo(() => new Map((comparison?.moved ?? []).map((m) => [m.guest, m])), [comparison]);
  const movedIds = useMemo(() => new Set(moved.keys()), [moved]);
  const added = useMemo(() => new Set((comparison?.added ?? []).map((a) => a.guest)), [comparison]);
  const changes = comparison?.tables ?? null;

  const seatingForSearch = shownSeating ?? {};
  const explained = useMemo<Explained | null>(() => {
    if (!selection || !shownSeating) return null;
    const ctx: ExplainContext = { event, seating: shownSeating, perWheelchair, venue, comparison };
    if (selection.kind === 'guest') return explainGuest(ctx, selection.id);
    if (selection.kind === 'table') return explainTable(ctx, selection.id);
    return explainRule({ ...ctx, event: shownEvent }, selection.id);
  }, [selection, shownSeating, event, shownEvent, perWheelchair, venue, comparison]);
  const family = useMemo(
    () => (selection?.kind === 'guest' && shownSeating ? familyOf(selection.id, event.guests, shownSeating) : null),
    [selection, event.guests, shownSeating],
  );

  const litGuests = useMemo(() => {
    const lit = new Set(explained?.guests ?? []);
    for (const member of family?.members ?? []) lit.add(member.guest.id);
    return lit;
  }, [explained, family]);
  const litTables = useMemo(() => {
    const lit = new Set(explained?.tables ?? []);
    for (const t of family?.tables ?? []) lit.add(t.table);
    return lit;
  }, [explained, family]);
  const spotlight = litGuests.size > 0;

  const counts = useMemo(() => {
    const shown = shownEvent.guests.filter((g) => shownSeating && Object.hasOwn(shownSeating, g.id));
    return Object.fromEntries(FILTERS.map((f) => [f.id, shown.filter((g) => matchesFilter(f.id, g, movedIds, added)).length])) as Record<
      FilterId,
      number
    >;
  }, [shownEvent, shownSeating, movedIds, added]);
  const familyIds = useMemo(() => new Set((family?.members ?? []).map((m) => m.guest.id)), [family]);

  // The first chip takes the hall's one tab stop, until another one has had focus.
  const chipIds = useMemo(() => {
    const ids: string[] = [];
    for (const table of hall.order) {
      if (affectedOnly && changes && !changes.has(table.id)) continue;
      for (const guest of byTable.get(table.id) ?? []) ids.push(guest.id);
    }
    return ids;
  }, [hall.order, byTable, affectedOnly, changes]);
  const tabStop = focusGuest !== null && chipIds.includes(focusGuest) ? focusGuest : (chipIds[0] ?? null);

  // Bring the selection into view.
  useEffect(() => {
    if (!selection || selection.scroll === 'none') return;
    const target =
      selection.kind === 'table'
        ? selection.id
        : selection.kind === 'guest'
          ? shownSeating?.[selection.id]
          : hall.order.find((t) => litTables.has(t.id))?.id;
    if (!target || !hallRef.current) return;
    const card = [...hallRef.current.querySelectorAll('[data-table]')].find((el) => el.getAttribute('data-table') === target);
    card?.scrollIntoView({ block: 'center', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
  }, [selection]); // only when the selection itself changes

  // Escape clears the selection, wherever the focus is.
  useEffect(() => {
    if (!selection) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape' && !e.defaultPrevented) onSelect(null);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [selection, onSelect]);

  function choose(result: SearchResult) {
    const table = result.kind === 'table' ? result.id : seatingForSearch[result.id];
    if (affectedOnly && changes && table && !changes.has(table)) onAffectedOnly(false);
    onSelect({ kind: result.kind, id: result.id, scroll: 'center' });
  }

  function onHallKeyDown(e: KeyboardEvent<HTMLOListElement>) {
    const target = e.target as HTMLElement;
    if (!target.classList.contains('chip-button') || !hallRef.current) return;
    const buttons = [...hallRef.current.querySelectorAll<HTMLButtonElement>('button.chip-button')];
    const i = buttons.indexOf(target as HTMLButtonElement);
    const cardOf = (b: HTMLElement) => b.closest('.table-card');
    let next: HTMLButtonElement | undefined;
    if (e.key === 'ArrowRight') next = buttons[i + 1];
    else if (e.key === 'ArrowLeft') next = buttons[i - 1];
    else if (e.key === 'Home') next = buttons[0];
    else if (e.key === 'End') next = buttons[buttons.length - 1];
    else if (e.key === 'ArrowDown') next = buttons.slice(i + 1).find((b) => cardOf(b) !== cardOf(target));
    else if (e.key === 'ArrowUp') {
      const previousCard = buttons.slice(0, i).reverse().find((b) => cardOf(b) !== cardOf(target));
      next = previousCard ? buttons.find((b) => cardOf(b) === cardOf(previousCard)) : undefined;
    } else return;
    e.preventDefault();
    if (next) {
      next.focus();
      setFocusGuest(next.closest('li')?.getAttribute('data-guest') ?? null);
    }
  }

  const planLabel = !plan
    ? 'No plan yet'
    : comparison
      ? before
        ? `Plan version ${comparison.previousVersion}, before the late RSVP`
        : `Plan version ${comparison.currentVersion}, after the late RSVP`
      : `Plan version ${plan.version}`;

  return (
    <section className="floor" aria-labelledby="floor-title" data-view={comparison ? view : undefined}>
      <div className="floor-head">
        <div>
          <h2 id="floor-title" tabIndex={-1}>
            Floor plan
          </h2>
          <p className="floor-version">{planLabel}</p>
        </div>
        {!plan && <p className="muted">The tables are empty. Press Generate seating plan to seat everyone.</p>}
      </div>

      {plan && (
        <div className="floor-tools">
          <GuestSearch guests={event.guests} seating={seatingForSearch} tables={event.tables} onChoose={choose} />
          <fieldset className="filters">
            <legend>Show</legend>
            <div className="segmented">
              {FILTERS.map((f) => (
                <label key={f.id} className="segment" data-checked={filter === f.id}>
                  <input type="radio" name="guest-filter" value={f.id} checked={filter === f.id} onChange={() => setFilter(f.id)} />
                  <span>
                    {f.label} <span className="segment-count">{counts[f.id]}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          {comparison && (
            <div className="rsvp-tools">
              <fieldset className="filters">
                <legend>Late RSVP</legend>
                <div className="segmented">
                  {(['before', 'after'] as const).map((v) => (
                    <label key={v} className="segment" data-checked={view === v}>
                      <input type="radio" name="plan-view" value={v} checked={view === v} onChange={() => onView(v)} />
                      <span>
                        {v === 'before' ? 'Before RSVP' : 'After RSVP'}{' '}
                        <span className="segment-count">v{v === 'before' ? comparison.previousVersion : comparison.currentVersion}</span>
                      </span>
                    </label>
                  ))}
                </div>
              </fieldset>
              <label className="check affected-toggle">
                <input type="checkbox" checked={affectedOnly} onChange={(e) => onAffectedOnly(e.target.checked)} />
                <span>Show affected tables only ({comparison.tables.size})</span>
              </label>
            </div>
          )}
        </div>
      )}

      <div className="floor-overview">
        <Legend perWheelchair={perWheelchair} hasChanges={comparison !== null} />
        <HallMap tables={event.tables} venue={venue} changes={changes} highlight={litTables} />
      </div>

      <div className="hall-frame">
        {venue && (
          <p className="hall-label" aria-hidden="true">
            {venue.front}
          </p>
        )}
        <ol
          ref={hallRef}
          className={hall.positioned ? 'hall positioned' : 'hall'}
          style={vars({ '--cols': hall.cols })}
          aria-label={venue ? `Tables, from the ${venue.front.toLowerCase()} to the ${venue.back.toLowerCase()}` : 'Tables, front to back'}
          onKeyDown={onHallKeyDown}
          data-spotlight={spotlight || undefined}
          data-filter={filter}
        >
          {venue && hall.positioned && <DanceFloor venue={venue} xs={hall.xs} ys={hall.ys} />}
          {hall.order.map((table) => (
            <TableCard
              key={table.id}
              table={table}
              place={hall.place.get(table.id) ?? { col: 1, row: 1 }}
              guests={byTable.get(table.id) ?? []}
              colors={colors}
              perWheelchair={perWheelchair}
              moved={moved}
              added={added}
              change={changes?.get(table.id)}
              ghost={affectedOnly && changes !== null && !changes.has(table.id)}
              lit={litTables.has(table.id)}
              selected={selection?.kind === 'table' && selection.id === table.id}
              chipState={(guest) => ({
                selected:
                  selection?.kind === 'guest' && selection.id === guest.id
                    ? 'guest'
                    : familyIds.has(guest.id)
                      ? 'family'
                      : litGuests.has(guest.id)
                        ? 'match'
                        : undefined,
                dimmed: spotlight ? !litGuests.has(guest.id) : filter !== 'all' && !matchesFilter(filter, guest, movedIds, added),
              })}
              tabStop={tabStop}
              before={before}
              onChip={(guest) =>
                onSelect(selection?.kind === 'guest' && selection.id === guest.id ? null : { kind: 'guest', id: guest.id, scroll: 'none' })
              }
              onFocusChip={(guest) => setFocusGuest(guest.id)}
              onTable={() =>
                onSelect(selection?.kind === 'table' && selection.id === table.id ? null : { kind: 'table', id: table.id, scroll: 'none' })
              }
            />
          ))}
        </ol>
        {venue && (
          <p className="hall-label" aria-hidden="true">
            {venue.back}
          </p>
        )}
      </div>

      <div className="selection-dock" aria-live="polite">
        {selection && explained && (
          <SelectionPanel kind={selection.kind} explained={explained} family={family} onClear={() => onSelect(null)} />
        )}
      </div>
    </section>
  );
}

function DanceFloor({ venue, xs, ys }: { venue: VenueLayout; xs: number[]; ys: number[] }) {
  const cols = venue.danceFloor.map((p) => xs.indexOf(p.x) + 1).filter((c) => c > 0);
  const rows = venue.danceFloor.map((p) => ys.indexOf(p.y) + 1).filter((r) => r > 0);
  if (cols.length !== venue.danceFloor.length || rows.length !== venue.danceFloor.length || new Set(rows).size !== 1) return null;
  return (
    <li className="landmark" aria-hidden="true" style={vars({ '--col': Math.min(...cols), '--span': Math.max(...cols) - Math.min(...cols) + 1, '--row': rows[0] })}>
      Dance floor
    </li>
  );
}

interface ChipState {
  selected?: 'guest' | 'family' | 'match';
  dimmed: boolean;
}

interface TableCardProps {
  table: Table;
  place: { col: number; row: number };
  guests: Guest[];
  colors: Map<string, string>;
  perWheelchair: number;
  moved: Map<string, MovedGuest>;
  added: Set<string>;
  change?: TableChange;
  ghost: boolean;
  lit: boolean;
  selected: boolean;
  chipState(guest: Guest): ChipState;
  tabStop: string | null;
  before: boolean;
  onChip(guest: Guest): void;
  onFocusChip(guest: Guest): void;
  onTable(): void;
}

export function TableCard(props: TableCardProps) {
  const { table, place, guests, colors, perWheelchair, moved, added, change, ghost, lit, selected } = props;
  const load = seatsTaken(guests, perWheelchair);
  const style = vars({ '--col': place.col, '--row': place.row });
  if (ghost) {
    return (
      <li className="table-card ghost" data-table={table.id} data-zone={table.zone} aria-hidden="true" style={style}>
        <span className="table-id">{table.id}</span>
      </li>
    );
  }
  return (
    <li
      className="table-card"
      data-table={table.id}
      data-zone={table.zone}
      data-accessible={table.accessible}
      data-changed={change ? 'true' : undefined}
      data-lit={lit || undefined}
      data-selected={selected || undefined}
      data-full={load >= table.capacity || undefined}
      style={style}
    >
      <div className="table-head">
        <h3 className="table-id">
          <button type="button" className="table-button" aria-pressed={selected} onClick={props.onTable}>
            {table.id}
            <span className="sr-only">: {ZONE_LABEL[table.zone]} zone{table.accessible ? ', accessible' : ''}. Show details.</span>
          </button>
        </h3>
        <span className="zone-tag" aria-hidden="true">
          {table.zone === 'warm' && <Icon name="sun" />}
          {table.zone === 'draughty' && <Icon name="snow" />}
          {ZONE_LABEL[table.zone]}
        </span>
        {table.accessible && (
          <span className="access-tag" aria-hidden="true">
            <Icon name="wheelchair" />
            Accessible
          </span>
        )}
        <span className="table-load">
          {load}/{table.capacity}
          <span className="sr-only"> seat-equivalents taken, {plural(guests.length, 'guest')}</span>
        </span>
      </div>
      {change && (
        <p className="change-tags">
          {change.movedOut > 0 && <span className="change-tag" data-kind="out">{`${change.movedOut} moved out`}</span>}
          {change.movedIn > 0 && <span className="change-tag" data-kind="in">{`${change.movedIn} moved in`}</span>}
          {change.added > 0 && <span className="change-tag" data-kind="new">{`+${change.added} new`}</span>}
        </p>
      )}
      {guests.length > 0 ? (
        <ul className="chips" aria-label={`Guests at ${table.id}`}>
          {guests.map((guest) => {
            const state = props.chipState(guest);
            return (
              <GuestChip
                key={guest.id}
                guest={guest}
                color={colors.get(guest.party_id) ?? '#8a8a8a'}
                move={moved.get(guest.id)}
                isNew={added.has(guest.id)}
                before={props.before}
                selected={state.selected}
                dimmed={state.dimmed}
                tabbable={props.tabStop === guest.id}
                onClick={() => props.onChip(guest)}
                onFocus={() => props.onFocusChip(guest)}
              />
            );
          })}
        </ul>
      ) : (
        <p className="table-empty">Empty</p>
      )}
    </li>
  );
}

interface GuestChipProps {
  guest: Guest;
  color: string;
  move?: MovedGuest;
  isNew: boolean;
  before: boolean;
  selected?: 'guest' | 'family' | 'match';
  dimmed: boolean;
  tabbable: boolean;
  onClick(): void;
  onFocus(): void;
}

export function GuestChip({ guest, color, move, isNew, before, selected, dimmed, tabbable, onClick, onFocus }: GuestChipProps) {
  const description = [
    guest.name,
    `age ${guest.age}`,
    guest.is_elder ? 'elder' : null,
    guest.uses_wheelchair ? 'wheelchair user' : null,
    `party ${guest.party_id}`,
    move ? (before ? `moves from ${move.from} to ${move.to} in the late RSVP` : `moved from ${move.from} to ${move.to}`) : null,
    isNew ? 'late RSVP' : null,
  ]
    .filter(Boolean)
    .join(', ');
  return (
    <li
      className="chip"
      data-guest={guest.id}
      data-party={guest.party_id}
      data-elder={guest.is_elder}
      data-wheelchair={guest.uses_wheelchair}
      data-moved={move ? 'true' : undefined}
      data-new={isNew ? 'true' : undefined}
      data-selected={selected}
      data-dimmed={dimmed || undefined}
      style={vars({ '--party': color })}
    >
      <button type="button" className="chip-button" tabIndex={tabbable ? 0 : -1} aria-pressed={selected === 'guest'} onClick={onClick} onFocus={onFocus}>
        <span className="chip-visual" aria-hidden="true">
          {move && <Icon name="moved" className="chip-mark" />}
          {isNew && <Icon name="plus" className="chip-mark" />}
          <span className="chip-name">{shortName(guest.name)}</span>
          {guest.is_elder && <Icon name="elder" className="chip-icon" />}
          {guest.uses_wheelchair && <Icon name="wheelchair" className="chip-icon" />}
        </span>
        <span className="sr-only">{description}</span>
      </button>
    </li>
  );
}

function Legend({ perWheelchair, hasChanges }: { perWheelchair: number; hasChanges: boolean }) {
  return (
    <ul className="legend" aria-label="Legend">
      <li>
        <span className="legend-swatch" data-zone="warm" aria-hidden="true" />
        <Icon name="sun" /> Warm table: elders first
      </li>
      <li>
        <span className="legend-swatch" data-zone="normal" aria-hidden="true" /> Normal table
      </li>
      <li>
        <span className="legend-swatch" data-zone="draughty" aria-hidden="true" />
        <Icon name="snow" /> Draughty table: no elders
      </li>
      <li>
        <Icon name="wheelchair" /> Accessible table, or a wheelchair user ({perWheelchair} seats)
      </li>
      <li>
        <Icon name="elder" /> Elder, 70 or older
      </li>
      <li>
        <span className="legend-chip" aria-hidden="true" /> Chip colour: the guest's family
      </li>
      {hasChanges && (
        <>
          <li>
            <span className="legend-chip legend-moved" aria-hidden="true">
              <Icon name="moved" />
            </span>
            Moved by the late RSVP
          </li>
          <li>
            <span className="legend-chip legend-new" aria-hidden="true">
              <Icon name="plus" />
            </span>
            Late RSVP guest
          </li>
        </>
      )}
      <li className="legend-tip">Select a guest to see their family, or a table to see why it is set up that way.</li>
    </ul>
  );
}
