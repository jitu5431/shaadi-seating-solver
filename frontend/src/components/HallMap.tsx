import { useId } from 'react';
import type { TableChange } from '../comparison';
import type { Table } from '../types';
import type { VenueLayout } from '../venues';

interface Props {
  tables: Table[];
  venue: VenueLayout | null;
  /** Tables a late RSVP changed. */
  changes: Map<string, TableChange> | null;
  /** Tables to point out: the selection's. */
  highlight: Set<string>;
}

const R = 3.4; // a table's radius in metres

function changeKind(change: TableChange | undefined): string | undefined {
  if (!change) return undefined;
  if (change.movedOut > 0 && change.movedIn === 0 && change.added === 0) return 'source';
  if (change.added > 0) return 'new';
  return 'destination';
}

/** The hall to scale, from the tables' coordinates in metres. For a hall the page knows
 * (see venues.ts) it adds the walls, stage, dance floor, entrance and step-free route; for
 * any other hall it shows the tables alone, inventing nothing. */
export function HallMap({ tables, venue, changes, highlight }: Props) {
  const id = useId();
  if (tables.length === 0) return null;
  const xs = tables.map((t) => t.x);
  const ys = tables.map((t) => t.y);
  const box = venue
    ? { x: -2, y: -2, w: venue.walls.width + 4, h: venue.walls.depth + 11 }
    : {
        x: Math.min(...xs) - 7,
        y: Math.min(...ys) - 7,
        w: Math.max(...xs) - Math.min(...xs) + 14,
        h: Math.max(...ys) - Math.min(...ys) + 14,
      };
  const labelled = tables.filter((t) => highlight.has(t.id) || changes?.has(t.id));
  const changed = [...(changes?.keys() ?? [])].sort();
  const description = [
    `${tables.length} tables at their places in the hall, coloured by zone; accessible tables have a dark ring.`,
    venue
      ? `${venue.front} along the top wall, ${venue.back.toLowerCase()} in the middle of the bottom wall. ${venue.stepFreeRouteDescription}`
      : 'The page has no layout for this hall, so no landmarks are shown.',
    changed.length ? `Tables the late RSVP changed: ${changed.join(', ')}.` : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <figure className="hall-map">
      <svg viewBox={`${box.x} ${box.y} ${box.w} ${box.h}`} role="img" aria-labelledby={`${id}-title`} aria-describedby={`${id}-desc`}>
        <title id={`${id}-title`}>Hall map, to scale</title>
        <desc id={`${id}-desc`}>{description}</desc>
        {venue && (
          <g className="map-venue">
            <rect className="map-walls" x={0} y={0} width={venue.walls.width} height={venue.walls.depth} />
            <rect className="map-stage" x={0} y={0} width={venue.walls.width} height={3.6} />
            <text className="map-label map-label-stage" x={venue.walls.width / 2} y={2.5}>
              {venue.front}
            </text>
            {venue.danceFloor.length > 0 && (
              <>
                <rect
                  className="map-dance"
                  x={Math.min(...venue.danceFloor.map((p) => p.x)) - 4.5}
                  y={Math.min(...venue.danceFloor.map((p) => p.y)) - 4.5}
                  width={Math.max(...venue.danceFloor.map((p) => p.x)) - Math.min(...venue.danceFloor.map((p) => p.x)) + 9}
                  height={Math.max(...venue.danceFloor.map((p) => p.y)) - Math.min(...venue.danceFloor.map((p) => p.y)) + 9}
                  rx={1.5}
                />
                <text
                  className="map-label"
                  x={(Math.min(...venue.danceFloor.map((p) => p.x)) + Math.max(...venue.danceFloor.map((p) => p.x))) / 2}
                  y={Math.min(...venue.danceFloor.map((p) => p.y)) + 1}
                >
                  Dance floor
                </text>
              </>
            )}
            <polyline className="map-route" points={venue.stepFreeRoute.map((p) => `${p.x},${p.y}`).join(' ')} />
            <line className="map-door" x1={venue.entrance.x - 3.5} y1={venue.entrance.y} x2={venue.entrance.x + 3.5} y2={venue.entrance.y} />
            <text className="map-label" x={venue.entrance.x} y={venue.entrance.y + 5.5}>
              {venue.back}
            </text>
          </g>
        )}
        {tables.map((t) => (
          <circle
            key={t.id}
            className="map-table"
            cx={t.x}
            cy={t.y}
            r={R}
            data-zone={t.zone}
            data-accessible={t.accessible || undefined}
            data-change={changeKind(changes?.get(t.id))}
            data-highlight={highlight.has(t.id) || undefined}
          />
        ))}
        {labelled.map((t) => (
          <text key={`l-${t.id}`} className="map-id" x={t.x} y={t.y - R - 1.2}>
            {t.id}
          </text>
        ))}
      </svg>
      <figcaption className="map-key">
        <span>
          <span className="map-key-swatch" data-zone="warm" aria-hidden="true" /> Warm
        </span>
        <span>
          <span className="map-key-swatch" data-zone="normal" aria-hidden="true" /> Normal
        </span>
        <span>
          <span className="map-key-swatch" data-zone="draughty" aria-hidden="true" /> Draughty
        </span>
        <span>
          <span className="map-key-swatch map-key-accessible" aria-hidden="true" /> Accessible
        </span>
        {venue && (
          <span>
            <span className="map-key-route" aria-hidden="true" /> Step-free route
          </span>
        )}
      </figcaption>
    </figure>
  );
}
