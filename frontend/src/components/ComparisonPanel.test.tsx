import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { buildComparison, type Seating } from '../comparison';
import { rsvpPlanFixture } from '../test/apiExamples';
import { lateRsvp, syntheticRsvpPlan } from '../test/synthetic';
import type { Plan } from '../types';
import { ComparisonPanel } from './ComparisonPanel';

function show(after: Seating, before: Seating, event = lateRsvp().event, extra: Partial<Plan> = {}, reasons: string[] = []) {
  const onShowAffected = vi.fn();
  const comparison = buildComparison(event, syntheticRsvpPlan(after, extra), before);
  render(<ComparisonPanel comparison={comparison} reasons={reasons} onShowAffected={onShowAffected} />);
  return { onShowAffected, panel: screen.getByTestId('comparison') };
}

const stats = (panel: HTMLElement) =>
  [...panel.querySelectorAll('.hero-stats li')].map((li) => [li.getAttribute('data-stat'), li.querySelector('.hero-stat-value')?.textContent]);

const statements = (panel: HTMLElement) =>
  within(within(panel).getByRole('list', { name: 'What the change means' }))
    .getAllByRole('listitem')
    .map((li) => [li.getAttribute('data-tone'), li.textContent]);

describe('ComparisonPanel', () => {
  it('leads with the share of existing seating preserved, computed from the two plans', async () => {
    const { event, before, after } = lateRsvp();
    const reason = 'The family needs 6 seat-equivalents, with a wheelchair user at an accessible table.';
    const { panel, onShowAffected } = show(after, before, event, {}, [reason]);

    expect(within(panel).getByRole('heading', { level: 2 })).toHaveTextContent('Late RSVP accommodatedSharma family');
    expect(panel.querySelector('.comparison-versions')).toHaveTextContent('Plan version 1 to version 2');
    expect(within(screen.getByTestId('preserved')).getByText('99.25%')).toBeInTheDocument();
    expect(screen.getByTestId('preserved')).toHaveTextContent('Existing seating preserved');
    expect(stats(panel)).toEqual([
      ['added', '+5'],
      ['unchanged', '397'],
      ['moved', '3'],
      ['protected', '0'],
      ['violations', '0'],
    ]);
    expect(within(panel).getByText('5 new guests accommodated while 99.25% of existing guests kept their original tables.')).toBeInTheDocument();
    expect(statements(panel)).toEqual([
      ['good', 'Only 3 existing guests moved.'],
      ['good', 'No elderly or wheelchair-using guest moved.'],
      ['good', 'All hard constraints satisfied.'],
      ['info', 'Sharma family is split across 2 tables: T41 (2 guests) and T42 (3 guests). The tables are next to each other.'],
      ['info', reason],
    ]);

    // the stayed-versus-moved bar, with its text equivalent
    const bar = panel.querySelector('.stay-bar')!;
    expect(bar).toHaveAttribute('aria-hidden', 'true');
    expect((bar.querySelector('.stay-bar-stayed') as HTMLElement).style.flexBasis).toBe('99.25%');
    expect((bar.querySelector('.stay-bar-moved') as HTMLElement).style.flexBasis).toBe('0.75%');
    expect(panel.querySelector('figcaption')).toHaveTextContent(
      '397 stayed at their table (99.25%) 3 moved (0.75%) out of 400 guests seated before the RSVP',
    );

    const moves = within(within(panel).getByRole('list', { name: 'Moved guests' })).getAllByRole('listitem');
    expect(moves.map((m) => m.getAttribute('data-guest'))).toEqual(['G011', 'G012', 'G021']);
    expect(moves[0]).toHaveTextContent('Guest G011 G011');
    expect(moves[0]).toHaveTextContent(', from T02 to T43');
    expect(moves[2]).toHaveTextContent(', from T03 to T44');
    const added = within(within(panel).getByRole('list', { name: 'Newly seated guests' })).getAllByRole('listitem');
    expect(added.map((a) => [a.getAttribute('data-guest'), a.querySelector('.move-route')?.textContent])).toEqual([
      ['G401', 'T41'],
      ['G402', 'T41'],
      ['G403', 'T42'],
      ['G404', 'T42'],
      ['G405', 'T42'],
    ]);

    await userEvent.click(within(panel).getByRole('button', { name: 'Show the affected tables on the floor plan' }));
    expect(onShowAffected).toHaveBeenCalledTimes(1);
  });

  it('lists every number in a table', async () => {
    const { event, before, after } = lateRsvp();
    const { panel } = show(after, before, event);
    await userEvent.click(within(panel).getByText('All numbers'));
    const rows = within(within(panel).getByRole('table')).getAllByRole('row').map((r) => [
      r.querySelector('th')?.textContent,
      r.querySelector('td')?.textContent,
    ]);
    expect(rows).toEqual([
      ['Guests seated before', '400'],
      ['Guests seated after', '405'],
      ['Newly seated guests', '5'],
      ['Existing guests moved', '3'],
      ['Existing guests unchanged', '397'],
      ['Existing seating preserved', '99.25% (397 of 400)'],
      ['Elders moved', '0'],
      ['Wheelchair users moved', '0'],
      ['Protected guests moved (each counted once)', '0'],
      ['Hard violations after the repair', '0'],
      ['Plan versions', 'from 1 to 2'],
      ['How the backend seated the family', rsvpPlanFixture().stage],
    ]);
  });

  it('says so when no existing guest moved', () => {
    const { event, before } = lateRsvp();
    const after: Seating = { ...before, G401: 'T41', G402: 'T41', G403: 'T41', G404: 'T41', G405: 'T41' };
    const { panel } = show(after, before, event, { metrics: { ...rsvpPlanFixture().metrics, together_rank: 0 } });
    expect(within(screen.getByTestId('preserved')).getByText('100%')).toBeInTheDocument();
    expect(panel.querySelector('.stay-bar-moved')).toBeNull();
    expect(statements(panel)[0]).toEqual(['good', 'No existing guest had to move.']);
    expect(statements(panel)[3]).toEqual(['good', 'Sharma family: all 5 guests sit together at T41.']);
    expect(within(panel).getByText('No existing guest had to move.', { selector: 'p' })).toBeInTheDocument();
    expect(within(panel).queryByRole('list', { name: 'Moved guests' })).toBeNull();
  });

  it('marks protected guests who moved, and a broken rule, as problems', () => {
    const { event, before, after } = lateRsvp();
    after.G009 = 'T45'; // an elder
    const { panel } = show(after, before, event, { metrics: { ...rsvpPlanFixture().metrics, hard_violations: 1 } });
    expect(within(panel).getByRole('heading', { level: 2 })).toHaveTextContent('Late RSVP result');
    expect(panel.querySelector('[data-stat="protected"]')).toHaveAttribute('data-ok', 'false');
    expect(panel.querySelector('[data-stat="violations"]')).toHaveAttribute('data-ok', 'false');
    expect(statements(panel).filter(([tone]) => tone === 'bad').map(([, text]) => text)).toEqual([
      '1 elderly or wheelchair-using guest had to move (1 elder, 0 wheelchair users).',
      '1 hard constraint violation after the repair.',
    ]);
  });
});
