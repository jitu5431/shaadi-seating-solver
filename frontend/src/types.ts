// The API's shapes (docs/api.md).

export type ItemType = 'table' | 'food' | 'stage' | 'dance' | 'entrance' | 'stairs' | 'washroom' | 'area';

export interface VenueItem {
  id: string;
  type: ItemType;
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
  /** Tables only. */
  seats?: number;
  shape?: 'round' | 'long';
  elders?: boolean;
}

export interface Floor {
  name: string;
  stepFree: boolean;
  items: VenueItem[];
}

export interface Venue {
  floors: Floor[];
}

export interface GuestDraft {
  /** Missing until the guest is saved. */
  id?: string;
  name: string;
  age: number;
  group: string;
  wheelchair: boolean;
}

export interface Guest extends GuestDraft {
  id: string;
}

export type NoticeStatus = 'sent' | 'failed' | 'no_email' | 'off' | 'standing';

/** A guest without a seat because the venue is too small, first in line first. */
export interface StandingGuest {
  id: string;
  name: string;
  age: number;
  wheelchair: boolean;
  group: string;
  points: number;
  why: string[];
}

export interface SeatRequest {
  id: string;
  name: string;
  age: number;
  wheelchair: boolean;
  group: string;
  groupFound: boolean;
  email: string;
  phone: string;
  createdAt: string;
  status: 'waiting' | 'confirmed' | 'seated';
  tableId: string | null;
  points: number;
  why: string[];
  notice: { status: NoticeStatus; tableId: string; at: string; tries: number } | null;
  message: string | null;
}

export interface Board {
  eventId: string;
  name: string;
  joinCode: string;
  endsAt: number;
  venue: Venue;
  guests: Guest[];
  assignments: Record<string, string> | null;
  seats: { total: number; used: number };
  requests: SeatRequest[];
  standing: StandingGuest[];
  filled: { name: string; tableId: string; why: string[]; notice: NoticeStatus }[];
}

export interface Execution {
  executionId: string;
  status: 'RUNNING' | 'SUCCEEDED' | 'FAILED';
  error: string | null;
}

export interface JoinRequest {
  name: string;
  age: number;
  group: string;
  wheelchair: boolean;
  email: string;
  phone: string;
}

export interface JoinStatus {
  name: string;
  status: SeatRequest['status'];
  table: string | null;
  floor: string | null;
}
