import { render, screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { eventAfterRsvpFixture, eventFixture, rsvpPlanFixture, solvePlanFixture } from '../test/apiExamples';
import { FloorPlan } from './FloorPlan';

function card(table: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[data-table="${table}"]`);
  if (!found) throw new Error(`No card for ${table}`);
  return found;
}

function chip(guest: string): HTMLElement {
  const found = document.querySelector<HTMLElement>(`[data-guest="${guest}"]`);
  if (!found) throw new Error(`No chip for ${guest}`);
  return found;
}

describe('FloorPlan zones', () => {
  it('shows every table, coloured and labelled by its zone', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    const list = screen.getByRole('list', { name: 'Tables, from the stage to the main entrance' });
    expect(within(list).getAllByRole('heading', { level: 3 }).map((h) => h.textContent)).toEqual([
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
    expect(card('T26')).toHaveAttribute('data-zone', 'normal');
    expect(within(card('T26')).getByText('Normal')).toBeInTheDocument();
    expect(card('T35')).toHaveAttribute('data-zone', 'draughty');
    expect(within(card('T35')).getByText('Draughty')).toBeInTheDocument();
  });

  it('marks the accessible tables', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    for (const id of ['T01', 'T02', 'T07']) expect(within(card(id)).getByText('Accessible')).toBeInTheDocument();
    for (const id of ['T03', 'T26', 'T35']) expect(within(card(id)).queryByText('Accessible')).toBeNull();
  });

  it('shows each table load in seat-equivalents, a wheelchair user counting 2', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    expect(card('T02').querySelector('.table-load')).toHaveTextContent('2/10'); // Lata Das in her wheelchair
    expect(card('T26').querySelector('.table-load')).toHaveTextContent('2/10'); // Arjun and Priya Arora
    expect(within(card('T01')).getByText('Empty')).toBeInTheDocument();
  });

  it('places the tables on the hall grid', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    expect(card('T35').style.getPropertyValue('--col')).toBe('5');
    expect(card('T35').style.getPropertyValue('--row')).toBe('5');
  });
});

describe('FloorPlan guest chips', () => {
  it('shows a chip per guest at their table, with elder and wheelchair icons', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    const lata = chip('G001');
    expect(card('T02')).toContainElement(lata);
    expect(within(lata).getByText('Lata')).toBeInTheDocument();
    expect(within(lata).getByText('🧓')).toBeInTheDocument();
    expect(within(lata).getByText('♿')).toBeInTheDocument();
    expect(within(lata).getByText('Lata Das, age 85, elder, wheelchair user, party P001')).toHaveClass('sr-only');

    const arjun = chip('G002');
    expect(card('T26')).toContainElement(arjun);
    expect(within(arjun).getByText('Arjun')).toBeInTheDocument();
    expect(within(arjun).queryByText('🧓')).toBeNull();
    expect(within(arjun).queryByText('♿')).toBeNull();
  });

  it('keeps a title on chips, such as Uncle', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    expect(within(chip('G375')).getByText('Uncle Rakesh')).toBeInTheDocument();
  });

  it('gives a party one colour', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    const colour = (id: string) => chip(id).style.getPropertyValue('--party');
    expect(colour('G002')).not.toBe('');
    expect(colour('G002')).toBe(colour('G003')); // both in party P002
    expect(colour('G200')).toBe(colour('G201')); // both in party P057
  });

  it('shows the hard rules as badges', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    const badges = screen.getByRole('list', { name: 'Hard rules' });
    expect(within(badges).getByText('Uncles apart: OK')).toBeInTheDocument();
    expect(within(badges).getByText('No elders in the draught: OK')).toBeInTheDocument();
    expect(within(badges).getByText('Wheelchair users at accessible tables: OK')).toBeInTheDocument();
  });

  it('flags a broken rule', () => {
    const plan = solvePlanFixture();
    plan.assignments.G081 = plan.assignments.G375;
    render(<FloorPlan event={eventFixture()} plan={plan} />);
    expect(screen.getByText('Uncles apart: broken')).toBeInTheDocument();
  });

  it('shows empty tables before there is a plan', () => {
    render(<FloorPlan event={eventFixture()} plan={null} />);
    expect(screen.getAllByText('Empty')).toHaveLength(9);
    expect(screen.queryByRole('list', { name: 'Hard rules' })).toBeNull();
    expect(screen.getByText(/No plan yet/)).toBeInTheDocument();
  });
});

describe('FloorPlan diff highlight', () => {
  it('highlights the guests a late RSVP moved, and the late guests, at their new tables', () => {
    render(<FloorPlan event={eventAfterRsvpFixture()} plan={rsvpPlanFixture()} />);
    const moved = [...document.querySelectorAll('[data-moved="true"]')].map((el) => el.getAttribute('data-guest'));
    expect(moved).toEqual(['G199', 'G200', 'G201']);
    const added = [...document.querySelectorAll('[data-new="true"]')].map((el) => el.getAttribute('data-guest'));
    expect(added).toEqual(['G401', 'G402', 'G403', 'G404', 'G405']);

    expect(card('T17')).toContainElement(chip('G199'));
    expect(card('T35')).toContainElement(chip('G200'));
    expect(within(chip('G199')).getByText(/moved from T07 to T17/)).toHaveClass('sr-only');
    expect(within(chip('G401')).getByText('Sharma #1')).toBeInTheDocument();
    expect(within(chip('G401')).getByText(/late RSVP/)).toBeInTheDocument();

    for (const id of ['T07', 'T16', 'T17', 'T35']) expect(card(id)).toHaveAttribute('data-changed', 'true');
    for (const id of ['T01', 'T02', 'T03', 'T26']) expect(card(id)).not.toHaveAttribute('data-changed');
  });

  it('highlights nothing for a plan from a solve', () => {
    render(<FloorPlan event={eventFixture()} plan={solvePlanFixture()} />);
    expect(document.querySelectorAll('[data-moved="true"], [data-new="true"]')).toHaveLength(0);
  });
});
