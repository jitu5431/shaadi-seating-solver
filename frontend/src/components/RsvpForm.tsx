import { useId, useRef, useState, type FormEvent } from 'react';
import type { RsvpRequest } from '../types';

export const MAX_GUESTS = 20;
export const MAX_NAME = 80;
const ELDER_AGE = 70;

interface GuestRow {
  key: number;
  age: string;
  wheelchair: boolean;
}

interface Errors {
  party?: string;
  ages: Record<number, string>;
}

interface Props {
  /** Why the form cannot be used yet (e.g. no plan), or null. */
  blockedReason: string | null;
  /** Why it cannot be sent now (e.g. the last RSVP's outcome is unknown), or null. */
  lockedReason?: string | null;
  busy: boolean;
  perWheelchair: number;
  /** Late parties already seated in the plan, by name: sending one again would seat it twice. */
  seatedParties?: string[];
  onSubmit(request: RsvpRequest): Promise<boolean>;
}

interface Example {
  party: string;
  guests: { age: string; wheelchair: boolean }[];
}

const EXAMPLE: Example = {
  party: 'Sharma family',
  guests: [
    { age: '72', wheelchair: true },
    { age: '45', wheelchair: false },
    { age: '43', wheelchair: false },
    { age: '12', wheelchair: false },
    { age: '9', wheelchair: false },
  ],
};

// A request the venue cannot meet, to show how the page explains it: 16 more wheelchair users
// need 32 seat-equivalents at accessible tables, more than the sample's 5 accessible tables
// have left. The server refuses it and keeps the plan.
const IMPOSSIBLE: Example = {
  party: 'Wheelchair group',
  guests: Array.from({ length: 16 }, () => ({ age: '40', wheelchair: true })),
};

function checkAge(value: string): string | null {
  if (value.trim() === '') return 'Enter an age.';
  const age = Number(value);
  if (!Number.isInteger(age) || age < 0 || age > 120) return 'Enter a whole number from 0 to 120.';
  return null;
}

/** A late RSVP: the party's name and one row per guest (age, wheelchair). It sends the
 * wheelchair users first, as the API expects ("the first ones listed"). */
export function RsvpForm({ blockedReason, lockedReason = null, busy, perWheelchair, seatedParties = [], onSubmit }: Props) {
  const ids = useId();
  const nextKey = useRef(2);
  const [party, setParty] = useState('');
  const [rows, setRows] = useState<GuestRow[]>([{ key: 1, age: '35', wheelchair: false }]);
  const [errors, setErrors] = useState<Errors>({ ages: {} });
  const nameInput = useRef<HTMLInputElement>(null);
  const ageInputs = useRef(new Map<number, HTMLInputElement>());
  const blocked = blockedReason !== null;

  function newRow(age = '35', wheelchair = false): GuestRow {
    return { key: nextKey.current++, age, wheelchair };
  }

  function update(key: number, change: Partial<GuestRow>) {
    setRows((current) => current.map((row) => (row.key === key ? { ...row, ...change } : row)));
    if (change.age !== undefined && errors.ages[key]) {
      setErrors((current) => ({ ...current, ages: { ...current.ages, [key]: checkAge(change.age!) ?? '' } }));
    }
  }

  function fill(example: Example) {
    setParty(example.party);
    setRows(example.guests.map((g) => newRow(g.age, g.wheelchair)));
    setErrors({ ages: {} });
  }

  function validate(): Errors {
    const found: Errors = { ages: {} };
    const name = party.trim();
    if (name === '') found.party = "Enter the party's name.";
    else if (name.length > MAX_NAME) found.party = `Use at most ${MAX_NAME} characters.`;
    else if (seatedParties.some((seated) => seated.toLowerCase() === name.toLowerCase())) {
      found.party = `“${name}” is already seated as a late RSVP. If this is another family, give it a different name.`;
    }
    for (const row of rows) {
      const problem = checkAge(row.age);
      if (problem) found.ages[row.key] = problem;
    }
    return found;
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (blocked || busy || lockedReason !== null) return;
    const found = validate();
    setErrors(found);
    if (found.party) {
      nameInput.current?.focus();
      return;
    }
    const firstBadAge = rows.find((row) => found.ages[row.key]);
    if (firstBadAge) {
      ageInputs.current.get(firstBadAge.key)?.focus();
      return;
    }
    const ordered = [...rows.filter((r) => r.wheelchair), ...rows.filter((r) => !r.wheelchair)];
    const seated = await onSubmit({
      party: party.trim(),
      size: rows.length,
      ages: ordered.map((r) => Number(r.age)),
      wheelchair: rows.filter((r) => r.wheelchair).length,
    });
    if (seated) {
      setParty('');
      setRows([newRow()]);
      setErrors({ ages: {} });
    }
  }

  const nameError = errors.party;
  const elders = rows.filter((r) => Number(r.age) >= ELDER_AGE && r.age.trim() !== '').length;
  const wheelchairs = rows.filter((r) => r.wheelchair).length;

  return (
    <section className="panel rsvp" aria-labelledby={`${ids}-title`}>
      <h2 id={`${ids}-title`}>Late RSVP</h2>
      <p className="muted">
        A family that answers late is seated in the current plan, moving as few seated guests as possible. Elders and
        wheelchair users are moved only if there is no other way.
      </p>
      {blocked && (
        <p className="form-blocked" role="note">
          {blockedReason}
        </p>
      )}
      {!blocked && lockedReason && (
        <p className="form-blocked" role="note" data-testid="rsvp-locked">
          {lockedReason}
        </p>
      )}
      <form onSubmit={submit} noValidate aria-describedby={blocked ? undefined : `${ids}-help`}>
        <fieldset disabled={blocked} className="plain">
          <div className="field">
            <label htmlFor={`${ids}-party`}>Party name</label>
            <input
              id={`${ids}-party`}
              ref={nameInput}
              type="text"
              value={party}
              autoComplete="off"
              placeholder="e.g. Sharma family"
              aria-invalid={nameError ? true : undefined}
              aria-describedby={nameError ? `${ids}-party-error` : undefined}
              onChange={(e) => {
                setParty(e.target.value);
                if (nameError) setErrors((current) => ({ ...current, party: undefined }));
              }}
            />
            {nameError && (
              <p className="field-error" id={`${ids}-party-error`}>
                {nameError}
              </p>
            )}
          </div>

          <fieldset className="guests">
            <legend>
              Guests <span className="heading-note">({rows.length} of at most {MAX_GUESTS})</span>
            </legend>
            <ol className="guest-rows">
              {rows.map((row, i) => {
                const ageError = errors.ages[row.key];
                const errorId = `${ids}-age-${row.key}-error`;
                return (
                  <li key={row.key} className="guest-row">
                    <span className="guest-number" aria-hidden="true">
                      {i + 1}
                    </span>
                    <label className="inline-field">
                      <span>Age</span>
                      <input
                        ref={(el) => {
                          if (el) ageInputs.current.set(row.key, el);
                          else ageInputs.current.delete(row.key);
                        }}
                        type="number"
                        inputMode="numeric"
                        min={0}
                        max={120}
                        step={1}
                        value={row.age}
                        aria-label={`Guest ${i + 1} age`}
                        aria-invalid={ageError ? true : undefined}
                        aria-describedby={ageError ? errorId : undefined}
                        onChange={(e) => update(row.key, { age: e.target.value })}
                      />
                    </label>
                    <label className="check">
                      <input
                        type="checkbox"
                        checked={row.wheelchair}
                        aria-label={`Guest ${i + 1} uses a wheelchair`}
                        onChange={(e) => update(row.key, { wheelchair: e.target.checked })}
                      />
                      <span>Wheelchair</span>
                    </label>
                    <button
                      type="button"
                      className="quiet"
                      aria-label={`Remove guest ${i + 1}`}
                      disabled={rows.length === 1}
                      onClick={() => setRows((current) => current.filter((r) => r.key !== row.key))}
                    >
                      Remove
                    </button>
                    {ageError && (
                      <p className="field-error" id={errorId}>
                        Guest {i + 1}: {ageError}
                      </p>
                    )}
                  </li>
                );
              })}
            </ol>
            <button
              type="button"
              className="secondary"
              disabled={rows.length >= MAX_GUESTS}
              onClick={() => setRows((current) => [...current, newRow()])}
            >
              Add a guest
            </button>
          </fieldset>

          <p className="form-help" id={`${ids}-help`}>
            {rows.length} {rows.length === 1 ? 'guest' : 'guests'}
            {elders > 0 && `, ${elders} ${elders === 1 ? 'elder' : 'elders'} (70 or older)`}
            {wheelchairs > 0 && `, ${wheelchairs} using a wheelchair (${perWheelchair} seats each, at an accessible table)`}.
          </p>

          <div className="form-actions">
            <button type="submit" className="primary" disabled={busy || lockedReason !== null}>
              Add late RSVP
            </button>
            <button type="button" className="secondary" onClick={() => fill(EXAMPLE)}>
              Use an example
            </button>
            <button type="button" className="quiet" onClick={() => fill(IMPOSSIBLE)}>
              Try an impossible request
            </button>
          </div>
        </fieldset>
      </form>
    </section>
  );
}
