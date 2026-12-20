import type { Explained } from '../explain';
import { plural } from '../plan';
import type { Family } from '../search';
import { Icon } from './Icon';

interface Props {
  kind: 'guest' | 'table' | 'rule';
  explained: Explained;
  /** For a guest: their party, as seated in the plan shown. */
  family: Family | null;
  onClear(): void;
}

const KIND = { guest: 'Guest', table: 'Table', rule: 'Hard rule' };

/** What is selected on the floor plan, in words: who or what it is, why it sits where it
 * does, and, for a guest, their whole family. Escape or Clear ends the selection. */
export function SelectionPanel({ kind, explained, family, onClear }: Props) {
  return (
    <section className="selection" aria-label="Selection" data-kind={kind}>
      <div className="selection-head">
        <p className="selection-kind">{KIND[kind]}</p>
        <h3 className="selection-title">{explained.title}</h3>
        <button type="button" className="quiet selection-clear" onClick={onClear}>
          <Icon name="cross" /> Clear <span className="key-hint">Esc</span>
        </button>
      </div>
      <ul className="selection-lines">
        {explained.lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      {family && (
        <div className="family" data-together={family.together}>
          <p className="family-summary">
            <Icon name="users" />
            <span>
              <strong>Family {family.partyId}</strong> · {plural(family.members.length, 'member')} ·{' '}
              {family.tables.length === 0
                ? 'not seated in the plan shown'
                : family.together
                  ? `sits together at ${family.tables[0].table}`
                  : `split across ${family.tables.length} tables: ${family.tables.map((t) => `${t.table} (${t.members})`).join(', ')}`}
            </span>
          </p>
          <p className="family-members">{family.members.map((m) => m.guest.name).join(' · ')}</p>
        </div>
      )}
    </section>
  );
}
