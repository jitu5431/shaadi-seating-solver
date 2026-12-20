// A made-up 400-guest event for the tests of the late-RSVP comparison: 46 tables of 12
// seat-equivalents, everyone seated by party, 10 guests to a table, so a table with a
// wheelchair user (2 seat-equivalents) is within its capacity. Its numbers are chosen by the
// tests, not taken from the sample: the page computes every figure from the plans it is given.
import type { Seating } from '../comparison';
import type { EventData, Guest, Plan, Table } from '../types';
import { rsvpPlanFixture } from './apiExamples';

export function syntheticGuest(id: string, party: string, age = 40, wheelchair = false): Guest {
  return { id, name: `Guest ${id}`, party_id: party, age, is_elder: age >= 70, uses_wheelchair: wheelchair };
}

/** 400 guests in parties of 4 at T01-T40; T41-T46 empty. G009 is 75, G010 uses a wheelchair. */
export function bigEvent(): { event: EventData; before: Seating } {
  const tables: Table[] = Array.from({ length: 46 }, (_, i) => ({
    id: `T${String(i + 1).padStart(2, '0')}`,
    capacity: 12,
    zone: 'normal',
    accessible: i < 5 || i === 40, // T41 is accessible: the late family's elder uses a wheelchair
    x: 10 * ((i % 8) + 1),
    y: 10 * Math.floor(i / 8) + 12,
  }));
  const guests: Guest[] = Array.from({ length: 400 }, (_, i) =>
    syntheticGuest(`G${String(i + 1).padStart(3, '0')}`, `P${String(Math.floor(i / 4) + 1).padStart(3, '0')}`, i === 8 ? 75 : 40, i === 9),
  );
  const before: Seating = Object.fromEntries(guests.map((g, i) => [g.id, tables[Math.floor(i / 10)].id]));
  const event: EventData = {
    eventId: 'big',
    // with the late family (see lateRsvp): 405 guests, 2 of them in wheelchairs
    counts: { guests: 405, parties: 101, tables: 46, rules: 0, seatsNeeded: 407, seats: 552 },
    guests,
    tables,
    rules: [],
  };
  return { event, before };
}

/** A late RSVP's plan (version 2, built on version 1) with these assignments. */
export function syntheticRsvpPlan(assignments: Seating, extra: Partial<Plan> = {}): Plan {
  return {
    ...rsvpPlanFixture(),
    version: 2,
    parentVersion: 1,
    party: { name: 'Sharma family', partyId: 'P999', guestIds: ['G401', 'G402', 'G403', 'G404', 'G405'] },
    assignments,
    ...extra,
  };
}

/** The late family arrives: 5 guests at T41 and T42, and a party of two plus one more move. */
export function lateRsvp() {
  const { event, before } = bigEvent();
  const late = ['G401', 'G402', 'G403', 'G404', 'G405'].map((id, i) => syntheticGuest(id, 'P999', i === 0 ? 72 : 40, i === 0));
  event.guests.push(...late);
  const after: Seating = { ...before, G011: 'T43', G012: 'T43', G021: 'T44' };
  late.forEach((g, i) => (after[g.id] = i < 2 ? 'T41' : 'T42'));
  return { event, before, after };
}
