import { useState } from 'react';
import type { Board, NoticeStatus, SeatRequest } from '../types';
import { itemName } from '../venue';

interface Props {
  board: Board;
  busy: boolean;
  onAct: (request: SeatRequest, action: 'seat' | 'notify' | 'remove') => void;
}

export const NOTICE: Record<NoticeStatus, string> = {
  sent: 'Emailed',
  failed: 'Email failed',
  no_email: 'No email given, use WhatsApp',
  off: 'Email is not set up',
  standing: 'They were standing: show them their seat',
};

export const joinLink = (code: string) => `${window.location.origin}${window.location.pathname}?join=${code}`;

function Person({ r }: { r: SeatRequest }) {
  return (
    <span>
      {r.name}
      <small>{r.group ? `With ${r.group}${r.groupFound ? '' : ' (not on the guest list)'}` : 'Came alone'}</small>
    </span>
  );
}

export function Requests({ board, busy, onAct }: Props) {
  const [copied, setCopied] = useState(false);
  const link = joinLink(board.joinCode);
  const waiting = board.requests.filter((r) => r.status === 'waiting');
  const placed = board.requests.filter((r) => r.status !== 'waiting');
  const names = new Map(board.venue.floors.flatMap((f) => f.items.map((i) => [i.id, `${itemName(i)}, ${f.name}`])));

  async function copy() {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false); // not allowed here: the link is selectable in its box
    }
  }

  return (
    <section aria-labelledby="requests-title">
      <div className="bar">
        <div>
          <h2 id="requests-title">Seat requests</h2>
          <p className="hint">Share this link. Anyone with it can ask for a seat, and sees nothing else.</p>
        </div>
        <div className="share">
          <input readOnly aria-label="Link for guests" value={link} onFocus={(e) => e.target.select()} />
          <button type="button" onClick={copy}>
            {copied ? 'Copied' : 'Copy link'}
          </button>
        </div>
      </div>

      <h3>Waiting, first in line first</h3>
      <p className="hint">Order: age, +30 for a wheelchair, +25 if their group is already seated. When two are equal, whoever asked first.</p>
      {waiting.length === 0 ? (
        <p className="empty">Nobody is waiting.</p>
      ) : (
        <ol className="queue">
          {waiting.map((r) => (
            <li key={r.id}>
              <Person r={r} />
              <span className="why">
                {r.why.map((w) => (
                  <span key={w} className="tag">
                    {w}
                  </span>
                ))}
              </span>
              <span className="actions">
                <button type="button" className="primary" disabled={busy || !board.assignments} onClick={() => onAct(r, 'seat')}>
                  Give seat
                </button>
                <button type="button" className="quiet" disabled={busy} aria-label={`Remove ${r.name}`} onClick={() => onAct(r, 'remove')}>
                  Remove
                </button>
              </span>
            </li>
          ))}
        </ol>
      )}
      {waiting.length > 0 && !board.assignments && <p className="hint">Arrange the seating first. Then you can give out free seats.</p>}

      {placed.length > 0 && (
        <>
          <h3>Got a seat</h3>
          <ul className="queue">
            {placed.map((r) => {
              const changed = r.tableId && r.notice && r.notice.tableId !== r.tableId;
              return (
                <li key={r.id}>
                  <Person r={r} />
                  <span className="why">
                    <strong>{r.tableId ? names.get(r.tableId) : 'Arrange again to get a table'}</strong>
                    <span className={r.notice?.status === 'sent' && !changed ? 'tag good' : 'tag warn'}>
                      {changed ? 'Table changed since they were told' : r.notice ? NOTICE[r.notice.status] : 'Not told yet'}
                    </span>
                  </span>
                  <span className="actions">
                    {r.message && r.phone && (
                      <a className="button" target="_blank" rel="noreferrer" href={`https://wa.me/${r.phone}?text=${encodeURIComponent(r.message)}`}>
                        WhatsApp
                      </a>
                    )}
                    {r.message && r.email && (
                      <button type="button" disabled={busy} onClick={() => onAct(r, 'notify')}>
                        Email again
                      </button>
                    )}
                  </span>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </section>
  );
}
