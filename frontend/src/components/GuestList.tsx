import { useState } from 'react';
import type { FormEvent } from 'react';
import type { GuestDraft } from '../types';
import { SAMPLE_GUESTS, parseGuests } from '../venue';

interface Props {
  guests: GuestDraft[];
  seats: number;
  arranged: boolean;
  dirty: boolean;
  busy: boolean;
  onChange: (guests: GuestDraft[]) => void;
  onSave: () => void;
}

const EMPTY = { name: '', age: '', group: '', wheelchair: false };

export function GuestList({ guests, seats, arranged, dirty, busy, onChange, onSave }: Props) {
  const [form, setForm] = useState(EMPTY);
  const [pasted, setPasted] = useState('');
  const [problem, setProblem] = useState('');
  const groups = [...new Set(guests.map((g) => g.group).filter(Boolean))].sort();
  const needed = guests.reduce((n, g) => n + (g.wheelchair ? 2 : 1), 0);

  function add(e: FormEvent) {
    e.preventDefault();
    onChange([{ name: form.name.trim(), age: Number(form.age), group: form.group.trim(), wheelchair: form.wheelchair }, ...guests]);
    // The next person is often from the same group.
    setForm({ ...EMPTY, group: form.group });
  }

  function paste() {
    const { guests: found, bad } = parseGuests(pasted);
    onChange([...found, ...guests]);
    setPasted(bad.join('\n'));
    setProblem(bad.length ? `${bad.length} ${bad.length === 1 ? 'line needs' : 'lines need'} a name and an age. Fix and add again.` : '');
  }

  const change = (index: number, value: Partial<GuestDraft>) => onChange(guests.map((g, i) => (i === index ? { ...g, ...value } : g)));

  return (
    <section aria-labelledby="guests-title">
      <div className="bar">
        <div>
          <h2 id="guests-title">Who is coming?</h2>
          <p className={needed > seats ? 'hint bad' : 'hint'}>
            {guests.length} guests need {needed} of {seats} seats
            {needed > seats && `. Add ${needed - seats} more seats in Venue.`}
          </p>
        </div>
        <button type="button" className="primary" onClick={onSave} disabled={!dirty || busy}>
          {dirty ? 'Save guests' : 'Saved'}
        </button>
      </div>

      <form className="row-form" onSubmit={add}>
        <label>
          Name
          <input required maxLength={80} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
        </label>
        <label className="short">
          Age
          <input required type="number" min={0} max={120} value={form.age} onChange={(e) => setForm({ ...form, age: e.target.value })} />
        </label>
        <label>
          Came with (group)
          <input list="groups" maxLength={60} value={form.group} placeholder="Sharma family" onChange={(e) => setForm({ ...form, group: e.target.value })} />
        </label>
        <label className="check">
          <input type="checkbox" checked={form.wheelchair} onChange={(e) => setForm({ ...form, wheelchair: e.target.checked })} />
          Wheelchair
        </label>
        <button type="submit">Add guest</button>
      </form>
      <datalist id="groups">
        {groups.map((g) => (
          <option key={g} value={g} />
        ))}
      </datalist>

      <details className="paste">
        <summary>Paste a list</summary>
        <label>
          One guest per line: name, age, group, wheelchair (yes or empty)
          <textarea rows={4} value={pasted} onChange={(e) => setPasted(e.target.value)} placeholder={'Kamla Sharma, 76, Sharma family, yes\nRohan Sharma, 24, Sharma family'} />
        </label>
        {problem && <p className="hint bad">{problem}</p>}
        <button type="button" onClick={paste} disabled={!pasted.trim()}>
          Add these guests
        </button>
      </details>

      {dirty && arranged && <p className="hint">New guests need a seat, so saving them clears the arrangement. Arrange again afterwards.</p>}

      {guests.length === 0 ? (
        <div className="empty">
          <p>No guests yet. Add them above, or try the app with made-up ones.</p>
          <button type="button" onClick={() => onChange(SAMPLE_GUESTS)}>
            Use {SAMPLE_GUESTS.length} sample guests
          </button>
        </div>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Age</th>
                <th>Group</th>
                <th>Wheelchair</th>
                <th>
                  <span className="sr">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {guests.map((g, i) => (
                <tr key={g.id ?? `new-${guests.length - i}`}>
                  <td>
                    <input aria-label={`Name of guest ${i + 1}`} maxLength={80} value={g.name} onChange={(e) => change(i, { name: e.target.value })} />
                  </td>
                  <td className="age">
                    <input aria-label={`Age of ${g.name}`} type="number" min={0} max={120} value={g.age} onChange={(e) => change(i, { age: Number(e.target.value) })} />
                  </td>
                  <td>
                    <input aria-label={`Group of ${g.name}`} list="groups" maxLength={60} value={g.group} onChange={(e) => change(i, { group: e.target.value })} />
                  </td>
                  <td>
                    <input aria-label={`${g.name} uses a wheelchair`} type="checkbox" checked={g.wheelchair} onChange={(e) => change(i, { wheelchair: e.target.checked })} />
                  </td>
                  <td>
                    <button type="button" className="quiet" aria-label={`Remove ${g.name}`} onClick={() => onChange(guests.filter((_, j) => j !== i))}>
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
