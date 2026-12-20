import { useCallback, useEffect, useState } from 'react';
import type { FormEvent } from 'react';
import { errorMessage } from '../api';
import type { Api } from '../api';
import { REFRESH_MS, setAddress } from '../config';
import type { JoinStatus } from '../types';

/** The public page: ask for a seat, then see where the request stands. */
export function JoinPage({ api, code, requestId }: { api: Api; code: string; requestId: string | null }) {
  const [wedding, setWedding] = useState<string | null>(null);
  const [request, setRequest] = useState(requestId);
  const [status, setStatus] = useState<JoinStatus | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [form, setForm] = useState({ name: '', age: '', group: '', wheelchair: false, email: '', phone: '' });

  useEffect(() => {
    api.getJoin(code).then((w) => setWedding(w.name), (e) => setError(errorMessage(e)));
  }, [api, code]);

  const check = useCallback(() => {
    if (!request) return;
    api.getRequest(code, request).then(
      (s) => {
        setStatus(s);
        setError('');
      },
      (e) => setError(errorMessage(e)),
    );
  }, [api, code, request]);

  useEffect(() => {
    check();
    const timer = setInterval(check, REFRESH_MS);
    return () => clearInterval(timer);
  }, [check]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError('');
    try {
      const { requestId: id } = await api.requestSeat(code, { ...form, age: Number(form.age) });
      setAddress({ join: code, request: id });
      setRequest(id);
    } catch (err) {
      setError(errorMessage(err));
    }
    setBusy(false);
  }

  const set = (key: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [key]: e.target.value });

  return (
    <main className="join">
      {wedding && <h1>{wedding}</h1>}
      {error && (
        <p className="message bad" role="alert">
          {error}
        </p>
      )}
      {request
        ? status && (
            <div className="card" role="status">
              {status.status === 'seated' ? (
                <>
                  <p>{status.name}, your seat is ready</p>
                  <p className="big">{status.table}</p>
                  <p>{status.floor}</p>
                </>
              ) : (
                <>
                  <h2>{status.status === 'waiting' ? `${status.name}, you are on the list` : `${status.name}, you have a seat`}</h2>
                  <p>
                    {status.status === 'waiting'
                      ? 'The hosts will tell you when a seat is free. You can also keep this page open.'
                      : 'The hosts are rearranging the tables. Your table will show here soon.'}
                  </p>
                </>
              )}
            </div>
          )
        : wedding && (
            <form className="card" onSubmit={submit}>
              <h2>Ask for a seat</h2>
              <label>
                Your name
                <input required maxLength={80} autoComplete="name" value={form.name} onChange={set('name')} />
              </label>
              <label>
                Age
                <input required type="number" min={0} max={120} value={form.age} onChange={set('age')} />
              </label>
              <label>
                Who did you come with?
                <input maxLength={60} placeholder="A family or a guest's full name" value={form.group} onChange={set('group')} />
                <small>Leave empty if you came alone.</small>
              </label>
              <label className="check">
                <input type="checkbox" checked={form.wheelchair} onChange={(e) => setForm({ ...form, wheelchair: e.target.checked })} />I use a wheelchair
              </label>
              <label>
                Email
                <input type="email" autoComplete="email" required={!form.phone} value={form.email} onChange={set('email')} />
              </label>
              <label>
                WhatsApp number
                <input type="tel" autoComplete="tel" value={form.phone} onChange={set('phone')} />
                <small>Give an email, a number, or both. Only the hosts see them.</small>
              </label>
              <button type="submit" className="primary" disabled={busy}>
                {busy ? 'Sending…' : 'Ask for a seat'}
              </button>
            </form>
          )}
    </main>
  );
}
