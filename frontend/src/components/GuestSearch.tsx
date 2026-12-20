import { useId, useMemo, useState, type KeyboardEvent } from 'react';
import type { Seating } from '../comparison';
import { searchHall, type SearchResult } from '../search';
import type { Guest, Table } from '../types';
import { Icon } from './Icon';

interface Props {
  guests: Guest[];
  seating: Seating;
  tables: Table[];
  onChoose(result: SearchResult): void;
}

/** Find a guest by name, guest id, party id or table, or a table by its id: a combobox
 * (type, then arrow keys and Enter, or tap a match). Duplicate names are told apart by
 * their id, party and table. */
export function GuestSearch({ guests, seating, tables, onChoose }: Props) {
  const id = useId();
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const { results, total } = useMemo(() => searchHall(query, guests, seating, tables), [query, guests, seating, tables]);
  const listId = `${id}-list`;
  const showList = open && query.trim() !== '';

  function choose(result: SearchResult) {
    onChoose(result);
    setQuery(result.kind === 'guest' ? result.label : result.id);
    setOpen(false);
    setActive(-1);
  }

  function onKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'ArrowDown' && results.length > 0) {
      e.preventDefault();
      setOpen(true);
      setActive((a) => (a + 1) % results.length);
    } else if (e.key === 'ArrowUp' && results.length > 0) {
      e.preventDefault();
      setOpen(true);
      setActive((a) => (a <= 0 ? results.length - 1 : a - 1));
    } else if (e.key === 'Enter') {
      if (!showList || results.length === 0) return;
      e.preventDefault();
      choose(results[active >= 0 ? active : 0]);
    } else if (e.key === 'Escape') {
      if (showList) {
        e.preventDefault();
        e.stopPropagation();
        setOpen(false);
        setActive(-1);
      } else if (query !== '') {
        e.preventDefault();
        e.stopPropagation();
        setQuery('');
      }
    }
  }

  const status =
    query.trim() === ''
      ? ''
      : total === 0
        ? 'No guest or table matches.'
        : total > results.length
          ? `${total} matches; showing the first ${results.length}. Type more to narrow them down.`
          : `${plural(total)}.`;

  return (
    <div className="search">
      <label className="search-label" htmlFor={`${id}-input`}>
        Find a guest or table
      </label>
      <div className="search-box">
        <Icon name="search" className="search-icon" />
        <input
          id={`${id}-input`}
          type="text"
          role="combobox"
          aria-expanded={showList}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={showList && active >= 0 ? `${id}-option-${active}` : undefined}
          aria-describedby={`${id}-hint`}
          autoComplete="off"
          spellCheck={false}
          placeholder="Name, guest id (G001), party (P001) or table (T07)"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setOpen(true);
            setActive(-1);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => setOpen(false)}
          onKeyDown={onKeyDown}
        />
      </div>
      <p className="sr-only" id={`${id}-hint`}>
        Use the up and down arrow keys to pick a match, and Enter to show it on the floor plan.
      </p>
      <ul id={listId} role="listbox" aria-label="Matches" className="search-results" hidden={!showList || results.length === 0}>
        {results.map((result, i) => (
          <li
            key={`${result.kind}-${result.id}`}
            id={`${id}-option-${i}`}
            role="option"
            aria-selected={i === active}
            className="search-option"
            data-kind={result.kind}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => choose(result)}
          >
            <Icon name={result.kind === 'table' ? 'table' : 'users'} className="search-option-icon" />
            <span className="search-option-text">
              <span className="search-option-label">{result.label}</span>
              <span className="search-option-detail">{result.detail}</span>
            </span>
          </li>
        ))}
      </ul>
      <p className="search-status" role="status">
        {status}
      </p>
    </div>
  );
}

function plural(n: number): string {
  return `${n} ${n === 1 ? 'match' : 'matches'}`;
}
