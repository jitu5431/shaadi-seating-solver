import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { buildComparison } from '../comparison';
import { eventAfterRsvpFixture, eventFixture, rsvpPlanFixture, solvePlanFixture } from '../test/apiExamples';
import type { EventData, Plan } from '../types';
import { SAMPLE_HALL, type VenueLayout } from '../venues';
import { FloorPlan, type PlanView, type Selection } from './FloorPlan';
import { RuleBadges } from './RuleBadges';
import { ruleChecks } from '../plan';

/** The floor plan with its selection, view and affected-only state, as the App holds them,
 * plus the rule badges that select a rule. */
function Harness({ event, plan, rsvp = false, venue = null }: { event: EventData; plan: Plan | null; rsvp?: boolean; venue?: VenueLayout | null }) {
  const [selection, setSelection] = useState<Selection | null>(null);
  const [view, setView] = useState<PlanView>('after');
  const [affectedOnly, setAffectedOnly] = useState(false);
  const comparison = rsvp && plan ? buildComparison(event, plan, solvePlanFixture().assignments) : null;
  return (
    <>
      {plan && (
        <RuleBadges
          checks={ruleChecks(event, plan.assignments)}
          selected={selection?.kind === 'rule' ? selection.id : null}
          onSelect={(id) => setSelection(id === null ? null : { kind: 'rule', id, scroll: 'center' })}
        />
      )}
      <FloorPlan
        event={event}
        plan={plan}
        comparison={comparison}
        venue={venue}
        selection={selection}
        onSelect={setSelection}
        view={view}
        onView={setView}
        affectedOnly={affectedOnly}
        onAffectedOnly={setAffectedOnly}
      />
    </>
  );
}

function solved() {
  return render(<Harness event={eventFixture()} plan={solvePlanFixture()} />);
}

function repaired() {
  return render(<Harness event={eventAfterRsvpFixture()} plan={rsvpPlanFixture()} rsvp />);
}

function card(table: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`.table-card[data-table="${table}"]`);
  if (!found) throw new Error(`No card for ${table}`);
  return found;
}

function chip(guest: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`.chip[data-guest="${guest}"]`);
  if (!found) throw new Error(`No chip for ${guest}`);
  return found;
}

const chipButton = (guest: string) => within(chip(guest)).getByRole('button');
const dimmed = () => [...document.querySelectorAll('.chip[data-dimmed]')].map((el) => el.getAttribute('data-guest'));
const ids = (selector: string) => [...document.querySelectorAll(selector)].map((el) => el.getAttribute('data-guest'));

describe('FloorPlan tables', () => {
  it('shows every table at its place, labelled by zone, with accessibility in words', () => {
    solved();
    const list = screen.getByRole('list', { name: 'Tables, front to back' });
    expect(within(list).getAllByRole('heading', { level: 3 }).map((h) => h.textContent?.slice(0, 3))).toEqual([
      'T01',
      'T02',
      'T03',
      'T07',
      'T08',
      'T16',
      'T17',
      'T26',
      'T35',
    ]);
    expect(card('T01')).toHaveAttribute('data-zone', 'warm');
    expect(within(card('T01')).getByText('Warm')).toBeInTheDocument();
    expect(within(card('T35')).getByText('Draughty')).toBeInTheDocument();
    for (const id of ['T01', 'T02', 'T07']) expect(within(card(id)).getByText('Accessible')).toBeVisible();
    for (const id of ['T03', 'T26', 'T35']) expect(within(card(id)).queryByText('Accessible')).toBeNull();
    expect(card('T35').style.getPropertyValue('--col')).toBe('5');
    expect(card('T35').style.getPropertyValue('--row')).toBe('5');
  });

  it('shows each load in seat-equivalents, a wheelchair user counting 2', () => {
    solved();
    expect(card('T02').querySelector('.table-load')).toHaveTextContent('2/10');
    expect(card('T26').querySelector('.table-load')).toHaveTextContent('2/10');
    expect(within(card('T01')).getByText('Empty')).toBeInTheDocument();
  });

  it('shows chips with elder and wheelchair marks, and a description for screen readers', () => {
    solved();
    expect(card('T02')).toContainElement(chip('G001'));
    expect(within(chip('G001')).getByText('Lata')).toBeInTheDocument();
    expect(chip('G001').querySelectorAll('.icon-elder, .icon-wheelchair')).toHaveLength(2);
    expect(within(chip('G001')).getByText('Lata Das, age 85, elder, wheelchair user, party P001')).toHaveClass('sr-only');
    expect(within(chip('G375')).getByText('Uncle Rakesh')).toBeInTheDocument();
    expect(chip('G002').style.getPropertyValue('--party')).toBe(chip('G003').style.getPropertyValue('--party'));
  });

  it('shows empty tables before there is a plan', () => {
    render(<Harness event={eventFixture()} plan={null} />);
    expect(screen.getAllByText('Empty')).toHaveLength(9);
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.getByText(/The tables are empty/)).toBeInTheDocument();
  });
});

describe('FloorPlan venue', () => {
  it('shows the stage, entrance and step-free route only for the known sample hall', () => {
    const { unmount } = render(<Harness event={eventFixture()} plan={solvePlanFixture()} venue={SAMPLE_HALL} />);
    expect(screen.getByRole('list', { name: 'Tables, from the stage to the main entrance' })).toBeInTheDocument();
    expect(document.querySelector('.map-route')).not.toBeNull();
    expect(screen.getByRole('img', { name: /Hall map/ })).toHaveAccessibleDescription(/A step-free route runs from the main entrance/);
    // A regression: the map's name included its whole description. The name is the title alone.
    expect(screen.getByRole('img', { name: /Hall map/ })).toHaveAccessibleName('Hall map, to scale');
    unmount();
    solved();
    expect(document.querySelector('.map-route')).toBeNull();
    expect(document.querySelector('.hall-label')).toBeNull();
    expect(screen.getByRole('img', { name: /Hall map/ })).toHaveAccessibleDescription(/no landmarks are shown/);
  });
});

describe('FloorPlan search', () => {
  it('finds a guest by part of their name, then shows them, their table and their family', async () => {
    const user = userEvent.setup();
    solved();
    const search = screen.getByRole('combobox', { name: 'Find a guest or table' });
    await user.type(search, 'priya');
    const options = screen.getAllByRole('option');
    expect(options.map((o) => o.textContent)).toEqual(['Priya AroraG003 · party P002 · table T26 (normal)']);
    await user.keyboard('{Enter}');

    expect(chip('G003')).toHaveAttribute('data-selected', 'guest');
    expect(chip('G002')).toHaveAttribute('data-selected', 'family');
    expect(dimmed()).toEqual(['G001', 'G375', 'G199', 'G081', 'G200', 'G201']); // hall order: T02, T03, T07, T08, T16
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
    const panel = screen.getByRole('region', { name: 'Selection' });
    expect(within(panel).getByRole('heading', { name: 'Priya Arora' })).toBeInTheDocument();
    expect(panel).toHaveTextContent('Age 50 · party P002 · table T26, normal zone.');
    expect(panel).toHaveTextContent('Family P002 · 2 members · sits together at T26');
  });

  it('finds a table, and guests by guest id or party id, with arrow keys', async () => {
    const user = userEvent.setup();
    solved();
    const search = screen.getByRole('combobox', { name: 'Find a guest or table' });
    await user.type(search, 'p057');
    expect(screen.getAllByRole('option').map((o) => o.querySelector('.search-option-label')?.textContent)).toEqual([
      'Anil Chauhan',
      'Isha Chauhan',
    ]);
    await user.keyboard('{ArrowDown}{ArrowDown}');
    expect(search).toHaveAttribute('aria-activedescendant', screen.getAllByRole('option')[1].id);
    await user.keyboard('{Enter}');
    expect(chip('G200')).toHaveAttribute('data-selected', 'guest');
    expect(screen.getByRole('region', { name: 'Selection' })).toHaveTextContent('Family P057 · 2 members · sits together at T16');

    await user.clear(search);
    await user.type(search, 'T07');
    await user.keyboard('{Enter}');
    expect(card('T07')).toHaveAttribute('data-selected', 'true');
    expect(screen.getByRole('region', { name: 'Selection' })).toHaveTextContent('This table is marked accessible: wheelchair users can sit here.');
  });

  it('says when nothing matches', async () => {
    const user = userEvent.setup();
    solved();
    await user.type(screen.getByRole('combobox', { name: 'Find a guest or table' }), 'zzz');
    expect(screen.getByText('No guest or table matches.')).toBeInTheDocument();
    expect(screen.queryAllByRole('option')).toHaveLength(0);
  });
});

describe('FloorPlan families', () => {
  it('highlights a family across the hall when a guest is tapped, and Escape clears it', async () => {
    const user = userEvent.setup();
    repaired();
    await user.click(chipButton('G403')); // Sharma family #3, at T16; the family is at T07 and T16
    expect(ids('.chip[data-selected]')).toEqual(['G401', 'G402', 'G403', 'G404', 'G405']);
    expect(chip('G403')).toHaveAttribute('data-selected', 'guest');
    expect(chipButton('G403')).toHaveAttribute('aria-pressed', 'true');
    const panel = screen.getByRole('region', { name: 'Selection' });
    expect(panel).toHaveTextContent('Family P111 · 5 members · split across 2 tables: T07 (2), T16 (3)');
    expect(dimmed()).toContain('G001'); // unrelated guests are dimmed, not removed
    expect(document.querySelectorAll('.chip')).toHaveLength(13);

    await user.keyboard('{Escape}');
    expect(document.querySelectorAll('.chip[data-selected], .chip[data-dimmed]')).toHaveLength(0);
    expect(screen.queryByRole('region', { name: 'Selection' })).toBeNull();
  });

  it('moves between guests with the arrow keys, one tab stop for the whole hall', async () => {
    const user = userEvent.setup();
    solved();
    const tabbable = [...document.querySelectorAll('.chip-button')].filter((b) => b.getAttribute('tabindex') === '0');
    expect(tabbable).toHaveLength(1);
    chipButton('G001').focus(); // T02: Lata
    await user.keyboard('{ArrowRight}');
    expect(chipButton('G375')).toHaveFocus(); // T03: Uncle Rakesh
    await user.keyboard('{ArrowDown}');
    expect(chipButton('G199')).toHaveFocus(); // the next table, T07: Meera
    await user.keyboard('{ArrowUp}');
    expect(chipButton('G375')).toHaveFocus();
    await user.keyboard('{End}');
    expect(chipButton('G003')).toHaveFocus(); // T26 is the last table with guests
    await user.keyboard('{Enter}');
    expect(chip('G003')).toHaveAttribute('data-selected', 'guest');
    await user.keyboard('{Home}');
    expect(chipButton('G001')).toHaveFocus();
  });
});

describe('FloorPlan filters', () => {
  it('dims the guests a quick filter leaves out, keeping every table and chip in place', async () => {
    const user = userEvent.setup();
    repaired();
    const before = document.querySelectorAll('.table-card, .chip').length;
    await user.click(screen.getByRole('radio', { name: /Elders/ }));
    expect(ids('.chip:not([data-dimmed])')).toEqual(['G001', 'G401']);
    await user.click(screen.getByRole('radio', { name: /Moved guests/ }));
    expect(ids('.chip:not([data-dimmed])')).toEqual(['G199', 'G200', 'G201']);
    await user.click(screen.getByRole('radio', { name: /Newly added guests/ }));
    expect(ids('.chip:not([data-dimmed])')).toEqual(['G401', 'G402', 'G403', 'G404', 'G405']);
    await user.click(screen.getByRole('radio', { name: /Wheelchair users/ }));
    expect(ids('.chip:not([data-dimmed])')).toEqual(['G001', 'G401']);
    expect(document.querySelectorAll('.table-card, .chip').length).toBe(before);
    expect(screen.getByRole('radio', { name: /Moved guests/ })).toHaveAccessibleName('Moved guests 3');
  });

  it('marks only guests as moved or new, not the legend that explains the marks', () => {
    // A regression: the legend's sample chips carried data-moved and data-new, so they were
    // counted, and found by the filters, as if they were guests.
    repaired();
    expect(document.querySelector('.legend .legend-moved')).not.toBeNull();
    expect(document.querySelector('.legend .legend-new')).not.toBeNull();
    expect(ids('[data-moved]')).toEqual(['G199', 'G200', 'G201']);
    expect(ids('[data-new]')).toEqual(['G401', 'G402', 'G403', 'G404', 'G405']);
  });
});

describe('FloorPlan rule badges', () => {
  it('locates the two uncles at their actual tables', async () => {
    const user = userEvent.setup();
    solved();
    await user.click(screen.getByRole('button', { name: /Uncles apart: OK/ }));
    expect(ids('.chip[data-selected="match"]')).toEqual(['G375', 'G081']);
    expect(card('T03')).toHaveAttribute('data-lit', 'true');
    expect(card('T08')).toHaveAttribute('data-lit', 'true');
    expect(screen.getByRole('region', { name: 'Selection' })).toHaveTextContent(
      'Uncle Rakesh (T03) and Uncle Mahesh (T08) sit at different tables because of an explicit seating rule.',
    );
    await user.click(screen.getByRole('button', { name: /Wheelchair users at accessible tables: OK/ }));
    expect(ids('.chip[data-selected="match"]')).toEqual(['G001']);
    expect(['T01', 'T02', 'T07'].map((t) => card(t).hasAttribute('data-lit'))).toEqual([true, true, true]);
  });
});

describe('FloorPlan after a late RSVP', () => {
  it('highlights the moved and new guests, and tags each changed table', () => {
    repaired();
    expect(ids('.chip[data-moved="true"]')).toEqual(['G199', 'G200', 'G201']);
    expect(ids('.chip[data-new="true"]')).toEqual(['G401', 'G402', 'G403', 'G404', 'G405']);
    expect(card('T17')).toContainElement(chip('G199'));
    expect(within(chip('G199')).getByText(/moved from T07 to T17/)).toHaveClass('sr-only');
    expect(within(card('T16')).getByText('2 moved out')).toBeInTheDocument();
    expect(within(card('T16')).getByText('+3 new')).toBeInTheDocument();
    expect(within(card('T35')).getByText('2 moved in')).toBeInTheDocument();
    for (const id of ['T07', 'T16', 'T17', 'T35']) expect(card(id)).toHaveAttribute('data-changed', 'true');
    for (const id of ['T01', 'T02', 'T03', 'T26']) expect(card(id)).not.toHaveAttribute('data-changed');
  });

  it('switches to the plan before the RSVP and back', async () => {
    const user = userEvent.setup();
    repaired();
    await user.click(screen.getByRole('radio', { name: /Before RSVP/ }));
    expect(screen.getByText('Plan version 1, before the late RSVP')).toBeInTheDocument();
    expect(document.querySelectorAll('.chip[data-new="true"]')).toHaveLength(0);
    expect(card('T07')).toContainElement(chip('G199')); // Meera at her table before the move
    expect(within(chip('G199')).getByText(/moves from T07 to T17 in the late RSVP/)).toBeInTheDocument();
    expect(document.querySelectorAll('.chip')).toHaveLength(8);
    await user.click(screen.getByRole('radio', { name: /After RSVP/ }));
    expect(card('T17')).toContainElement(chip('G199'));
    expect(document.querySelectorAll('.chip')).toHaveLength(13);
  });

  it('shows only the affected tables, keeping the others as outlines in place', async () => {
    const user = userEvent.setup();
    repaired();
    await user.click(screen.getByRole('checkbox', { name: 'Show affected tables only (4)' }));
    const full = [...document.querySelectorAll('.table-card:not(.ghost)')].map((el) => el.getAttribute('data-table'));
    expect(full).toEqual(['T07', 'T16', 'T17', 'T35']);
    expect(document.querySelectorAll('.table-card.ghost')).toHaveLength(5);
    expect(document.querySelector('.table-card.ghost[data-table="T01"]')).toHaveAttribute('aria-hidden', 'true');
  });
});
