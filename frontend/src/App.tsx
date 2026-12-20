import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { createApi, errorMessage, isNotFound } from './api';
import type { Api } from './api';
import { GuestList } from './components/GuestList';
import { JoinPage } from './components/JoinPage';
import { NOTICE, Requests } from './components/Requests';
import { Seating } from './components/Seating';
import { VenueCanvas } from './components/VenueCanvas';
import { VenueEditor } from './components/VenueEditor';
import { API_URL, MAX_WAIT_MS, POLL_MS, REFRESH_MS, SOLVE_ATTEMPTS, SOLVE_SECONDS, lastWedding, setAddress } from './config';
import type { Board, GuestDraft, Venue } from './types';
import { PRESETS, itemName, seatsOf, tablesOf } from './venue';

const TABS = ['Venue', 'Guests', 'Seating', 'Requests'] as const;
type Tab = (typeof TABS)[number];
type Message = { text: string; bad?: boolean };

export default function App({ api: given }: { api?: Api }) {
  const api = useMemo(() => given ?? (API_URL === null ? null : createApi(API_URL)), [given]);
  const params = new URLSearchParams(window.location.search);
  const code = params.get('join');
  if (!api) return <p className="message bad">This build has no API address. Set VITE_API_URL and build again.</p>;
  if (code) return <JoinPage api={api} code={code} requestId={params.get('request')} />;
  return <Organiser api={api} />;
}

function Start({ api, onStart }: { api: Api; onStart: (board: Board) => void }) {
  const [name, setName] = useState('');
  const [preset, setPreset] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function start(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      onStart(await api.createWedding(name.trim(), PRESETS[preset].venue));
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  }

  return (
    <form className="start" onSubmit={start}>
      <h1>Plan your wedding seating</h1>
      <p>Draw the venue, add your guests, and everyone gets a seat with their family.</p>
      <label>
        Name of the wedding
        <input required maxLength={80} placeholder="Asha and Ravi" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <fieldset>
        <legend>Start from</legend>
        <div className="presets">
          {PRESETS.map((p, i) => (
            <label key={p.name} className="preset">
              <input type="radio" name="preset" checked={preset === i} onChange={() => setPreset(i)} />
              <VenueCanvas floor={p.venue.floors[0]} />
              <strong>{p.name}</strong>
              <small>{p.about}</small>
            </label>
          ))}
        </div>
      </fieldset>
      {error && (
        <p className="message bad" role="alert">
          {error}
        </p>
      )}
      <button type="submit" className="primary" disabled={busy}>
        {busy ? 'Creating…' : 'Create venue'}
      </button>
    </form>
  );
}

function Organiser({ api }: { api: Api }) {
  const [board, setBoard] = useState<Board | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<Tab>('Venue');
  const [venueDraft, setVenueDraft] = useState<Venue | null>(null);
  const [guestDraft, setGuestDraft] = useState<GuestDraft[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [arranging, setArranging] = useState(false);
  const [message, setMessage] = useState<Message | null>(null);
  // Counts the changes sent, so that a refresh that started before one never overwrites its answer.
  const changes = useRef(0);

  const open = useCallback((next: Board) => {
    setAddress({ event: next.eventId });
    setBoard(next);
  }, []);

  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get('event') ?? lastWedding();
    if (!id) return setLoading(false);
    api
      .getBoard(id)
      .then(open, (e) => setMessage({ text: isNotFound(e) ? 'That wedding is no longer here. Weddings are kept for 7 days.' : errorMessage(e), bad: true }))
      .finally(() => setLoading(false));
  }, [api, open]);

  const unsaved = venueDraft !== null || guestDraft !== null;
  useEffect(() => {
    if (!unsaved) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [unsaved]);

  // New requests appear by themselves while the list is open.
  const eventId = board?.eventId;
  useEffect(() => {
    if (tab !== 'Requests' || !eventId) return;
    const refresh = () => {
      const before = changes.current;
      if (document.hidden) return;
      api.getBoard(eventId).then(
        (next) => changes.current === before && setBoard(next),
        () => {}, // the next refresh tries again
      );
    };
    refresh();
    const timer = setInterval(refresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [api, tab, eventId]);

  /** Send a change and show its answer. Rethrows nothing: an error becomes the message. */
  async function run(work: () => Promise<Message | void>) {
    changes.current++;
    setBusy(true);
    setMessage(null);
    try {
      const done = await work();
      if (done) setMessage(done);
    } catch (e) {
      setMessage({ text: errorMessage(e), bad: true });
    }
    changes.current++;
    setBusy(false);
  }

  async function saveDrafts(id: string): Promise<void> {
    if (venueDraft) {
      setBoard(await api.saveVenue(id, venueDraft));
      setVenueDraft(null);
    }
    if (guestDraft) {
      setBoard(await api.saveGuests(id, guestDraft));
      setGuestDraft(null);
    }
  }

  async function arrange(id: string): Promise<Message> {
    await saveDrafts(id);
    let run = await api.startSolve(id, {
      attempts: SOLVE_ATTEMPTS,
      seconds: SOLVE_SECONDS,
      keepGroups: true,
      allowStanding: true,
    });
    const until = Date.now() + MAX_WAIT_MS;
    while (run.status === 'RUNNING' && Date.now() < until) {
      await new Promise((r) => setTimeout(r, POLL_MS));
      run = await api.getExecution(run.executionId);
    }
    if (run.status === 'RUNNING') return { text: 'This is taking longer than usual. Reload the page in a minute.', bad: true };
    if (run.status === 'FAILED') return { text: run.error ?? 'The seating could not be arranged.', bad: true };
    const next = await api.getBoard(id);
    setBoard(next);
    const standing = next.standing?.length ?? 0;
    if (!standing) return { text: 'Everyone has a seat.' };
    return {
      text:
        `There are not enough seats: ${standing} ${standing === 1 ? 'guest stands' : 'guests stand'} for now. ` +
        'Elders and wheelchair users were seated first. Freed seats go to the first in line (see Seating).',
    };
  }

  if (loading) return <p className="message">Loading…</p>;
  if (!board)
    return (
      <main>
        {message && <p className={`message ${message.bad ? 'bad' : ''}`}>{message.text}</p>}
        <Start
          api={api}
          onStart={(b) => {
            setMessage(null);
            open(b);
          }}
        />
      </main>
    );

  const id = board.eventId;
  const venue = venueDraft ?? board.venue;
  const guests = guestDraft ?? board.guests;
  const waiting = board.requests.filter((r) => r.status === 'waiting').length;
  const names = new Map(board.venue.floors.flatMap((f) => f.items.map((i) => [i.id, itemName(i)])));
  const told = (next: Board): string =>
    next.filled.map((f) => `${f.name} now has ${names.get(f.tableId)}. ${NOTICE[f.notice]}.`).join(' ');
  const counts: Partial<Record<Tab, number>> = { Guests: guests.length, Requests: waiting };
  const changed: Partial<Record<Tab, boolean>> = { Venue: venueDraft !== null, Guests: guestDraft !== null };

  return (
    <>
      <header>
        <h1>{board.name}</h1>
        <p className="hint">
          Keep this page's address private: it opens your plan. Kept until{' '}
          {new Date(board.endsAt * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'long' })}.
        </p>
        <nav aria-label="Steps">
          {TABS.map((t) => (
            <button key={t} type="button" aria-current={tab === t ? 'page' : undefined} onClick={() => setTab(t)}>
              {t}
              {!!counts[t] && <span className="count">{counts[t]}</span>}
              {changed[t] && <span className="unsaved">unsaved</span>}
            </button>
          ))}
        </nav>
      </header>
      <main>
        <div role={message?.bad ? 'alert' : 'status'}>
          {message && (
            <p className={`message ${message.bad ? 'bad' : 'good'}`}>
              {message.text}
              <button type="button" className="quiet" onClick={() => setMessage(null)}>
                Close
              </button>
            </p>
          )}
        </div>
        {tab === 'Venue' && (
          <VenueEditor
            venue={venue}
            dirty={venueDraft !== null}
            busy={busy}
            onChange={setVenueDraft}
            onSave={() =>
              run(async () => {
                const next = await api.saveVenue(id, venue);
                setBoard(next);
                setVenueDraft(null);
                if (board.assignments && !next.assignments) return { text: 'Venue saved. The old seating no longer fits it: arrange again in Seating.' };
              })
            }
          />
        )}
        {tab === 'Guests' && (
          <GuestList
            guests={guests}
            seats={seatsOf(tablesOf(venue))}
            arranged={board.assignments !== null}
            dirty={guestDraft !== null}
            busy={busy}
            onChange={setGuestDraft}
            onSave={() =>
              run(async () => {
                setBoard(await api.saveGuests(id, guests));
                setGuestDraft(null);
              })
            }
          />
        )}
        {tab === 'Seating' && (
          <Seating
            board={board}
            unsaved={unsaved}
            busy={busy}
            arranging={arranging}
            onArrange={() => {
              setArranging(true);
              void run(() => arrange(id)).finally(() => setArranging(false));
            }}
            onFree={(guest) =>
              run(async () => {
                const next = await api.freeSeat(id, guest.id);
                setBoard(next);
                setGuestDraft((d) => d && d.filter((g) => g.id !== guest.id));
                return { text: `${guest.name}'s seat is free. ${told(next) || 'Nobody waiting fits it.'}` };
              })
            }
          />
        )}
        {tab === 'Requests' && (
          <Requests
            board={board}
            busy={busy}
            onAct={(request, action) =>
              run(async () => {
                const next = await api.actOnRequest(id, request.id, action);
                setBoard(next);
                if (action === 'seat') return { text: told(next) };
                if (action === 'notify') return { text: `${request.name}: ${NOTICE[next.requests.find((r) => r.id === request.id)!.notice!.status]}.` };
              })
            }
          />
        )}
      </main>
    </>
  );
}
