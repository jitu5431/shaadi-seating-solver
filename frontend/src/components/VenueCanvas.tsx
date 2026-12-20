import type { KeyboardEvent, PointerEvent, ReactNode, Ref } from 'react';
import type { Floor, Guest, VenueItem } from '../types';
import { HEIGHT, WIDTH, chairs, itemName } from '../venue';

interface Props {
  floor: Floor;
  selected?: string | null;
  /** Guests by table. Chairs are drawn as taken or free only when this is given. */
  seated?: Map<string, Guest[]>;
  /** Guests to pick out, such as one family. */
  highlight?: Set<string>;
  /** Which items can be selected; none when missing. */
  canSelect?: (item: VenueItem) => boolean;
  onSelect?: (item: VenueItem) => void;
  onItemPointerDown?: (item: VenueItem, event: PointerEvent<SVGGElement>) => void;
  onItemKeyDown?: (item: VenueItem, event: KeyboardEvent<SVGGElement>) => void;
  onPointerDown?: (event: PointerEvent<SVGSVGElement>) => void;
  onPointerMove?: (event: PointerEvent<SVGSVGElement>) => void;
  onPointerUp?: (event: PointerEvent<SVGSVGElement>) => void;
  onPointerCancel?: (event: PointerEvent<SVGSVGElement>) => void;
  svgRef?: Ref<SVGSVGElement>;
  className?: string;
  children?: ReactNode;
}

/** Who is on each chair, in order; a wheelchair user takes two. */
function onChairs(guests: Guest[]): Guest[] {
  return guests.flatMap((g) => (g.wheelchair ? [g, g] : [g]));
}

function Table({ item, guests, highlight }: { item: VenueItem; guests?: Guest[]; highlight?: Set<string> }) {
  const taken = guests ? onChairs(guests) : [];
  return (
    <>
      {chairs(item).map((c, i) => {
        const guest = taken[i];
        const state = !guests ? 'plain' : !guest ? 'free' : highlight?.has(guest.id) ? 'found' : 'taken';
        return <circle key={i} cx={c.x} cy={c.y} r={0.7} className={`chair ${state}`} />;
      })}
      <rect
        x={-item.w / 2}
        y={-item.h / 2}
        width={item.w}
        height={item.h}
        rx={item.shape === 'round' ? item.w / 2 : 0.5}
        className={item.elders ? 'top elders' : 'top'}
      />
      <text className="table-name">{item.label && item.label.length <= 4 ? item.label : item.id.replace(/^T/, '')}</text>
    </>
  );
}

/** One floor, drawn to scale. Areas lie under the tables. */
export function VenueCanvas(props: Props) {
  const { floor, selected, seated, highlight, canSelect, onSelect, onItemPointerDown, onItemKeyDown, className = '', children } = props;
  const items = [...floor.items].sort((a, b) => Number(a.type === 'table') - Number(b.type === 'table'));
  return (
    <svg
      ref={props.svgRef}
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      className={`canvas ${className}`}
      role={canSelect ? 'group' : 'img'}
      aria-label={`Plan of ${floor.name}`}
      onPointerDown={props.onPointerDown}
      onPointerMove={props.onPointerMove}
      onPointerUp={props.onPointerUp}
      onPointerCancel={props.onPointerCancel}
    >
      {items.map((item) => {
        const active = canSelect?.(item) ?? false;
        const guests = seated?.get(item.id) ?? [];
        const count = seated && item.type === 'table' ? `, ${onChairs(guests).length} of ${item.seats} seats taken` : '';
        return (
          <g
            key={item.id}
            transform={`translate(${item.x} ${item.y})`}
            className={`item ${item.type} ${active ? 'active' : ''} ${selected === item.id ? 'selected' : ''}`}
            {...(active && {
              role: 'button',
              tabIndex: 0,
              'aria-label': itemName(item) + count,
              'aria-pressed': selected === item.id,
              onClick: () => onSelect?.(item),
              onPointerDown: (e: PointerEvent<SVGGElement>) => onItemPointerDown?.(item, e),
              onKeyDown: (e: KeyboardEvent<SVGGElement>) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onSelect?.(item);
                } else onItemKeyDown?.(item, e);
              },
            })}
          >
            {item.type === 'table' ? (
              <Table item={item} guests={seated && guests} highlight={highlight} />
            ) : (
              <>
                <rect x={-item.w / 2} y={-item.h / 2} width={item.w} height={item.h} rx={0.8} className="zone" />
                <text
                  className="zone-name"
                  transform={item.h > item.w * 1.4 ? 'rotate(-90)' : undefined}
                  fontSize={Math.min(2.4, (Math.max(item.w, item.h) / itemName(item).length) * 1.75)}
                >
                  {itemName(item)}
                </text>
              </>
            )}
          </g>
        );
      })}
      {children}
    </svg>
  );
}

export function FloorTabs({ floors, current, onChange }: { floors: Floor[]; current: number; onChange: (i: number) => void }) {
  return (
    <div className="floors" role="group" aria-label="Floors">
      {floors.map((f, i) => (
        <button key={i} type="button" className="chip" aria-pressed={i === current} onClick={() => onChange(i)}>
          {f.name}
        </button>
      ))}
    </div>
  );
}
