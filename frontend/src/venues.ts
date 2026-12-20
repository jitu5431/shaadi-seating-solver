// Venue layouts: what the page knows about a hall beyond its tables. The event data has
// only the tables (positions in metres, zones, accessibility), so landmarks such as the
// stage, the entrance and the step-free route are shown only for a hall described here.
// Any other hall gets its tables at their positions and nothing invented around them.
import { canonicalJson, sha256Hex } from './fingerprint';
import type { Table, Zone } from './types';

export interface Point {
  x: number;
  y: number;
}

export interface VenueLayout {
  id: string;
  name: string;
  /** SHA-256 of canonicalJson({tables}) for the tables this layout describes. */
  tablesSha256: string;
  /** The walls, in metres: x from 0 to width, y from 0 (the front wall) to depth. */
  walls: { width: number; depth: number };
  /** The landmark along the front wall, and the one in the back wall. */
  front: string;
  back: string;
  entrance: Point;
  /** Table places in the front row left free for the dance floor. */
  danceFloor: Point[];
  /** Where each zone is in this hall. */
  zoneNotes: Partial<Record<Zone, string>>;
  /** A step-free path for wheelchairs, in metres, and how near it every accessible table is. */
  stepFreeRoute: Point[];
  stepFreeReach: number;
  stepFreeRouteDescription: string;
}

/** The sample hall of scripts/generate_sample_event.py: the stage along the top wall, with
 * heaters by the front row (WARM_ROW), the dance floor in front of it (DANCE_FLOOR), the
 * draughty tables nearest the entrance (DRAUGHTY), the main entrance in the middle of the bottom
 * wall (MAIN_ENTRANCE, so the hall is 90 m wide and 72 m deep), and the step-free route
 * from the entrance along the back aisle, up the left aisle and across the front aisle to
 * T02 (STEP_FREE_ROUTE, STEP_FREE_REACH). A test checks these against the generator. */
export const SAMPLE_HALL: VenueLayout = {
  id: 'sample-hall',
  name: 'Sample winter wedding hall',
  tablesSha256: 'c8c017fa934393ce6aa5df81c8019157239e5cb9b5c08eeef6b8a4b9379cb6af',
  walls: { width: 90, depth: 72 },
  front: 'Stage',
  back: 'Main entrance',
  entrance: { x: 45, y: 72 },
  danceFloor: [
    { x: 40, y: 12 },
    { x: 50, y: 12 },
  ],
  zoneNotes: {
    warm: 'In the front row, by the stage heaters.',
    draughty: 'Nearest the main entrance.',
  },
  stepFreeRoute: [
    { x: 45, y: 72 },
    { x: 45, y: 68 },
    { x: 4, y: 68 },
    { x: 4, y: 6 },
    { x: 24, y: 6 },
  ],
  stepFreeReach: 6.5,
  stepFreeRouteDescription:
    'A step-free route runs from the main entrance along the back aisle, up the left aisle and across the ' +
    'front aisle to T02. Every accessible table is within 6.5 m of it.',
};

export const VENUES: VenueLayout[] = [SAMPLE_HALL];

/** The layout for these tables, or null for a hall the page does not know. */
export function venueFor(tables: Table[]): VenueLayout | null {
  const hash = sha256Hex(canonicalJson({ tables }));
  return VENUES.find((v) => v.tablesSha256 === hash) ?? null;
}
